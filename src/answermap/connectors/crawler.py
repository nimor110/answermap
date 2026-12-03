"""Polite website crawler driven by the sitemap.

- Reads robots.txt, follows its Sitemap lines (or a sitemap given by the user),
  expands sitemap indexes and keeps URLs under the chosen path prefix.
- Respects robots.txt rules and waits between requests.
- Caches raw HTML on disk so re-runs do not hit the site again.
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator
from urllib import robotparser
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from ..models import Article
from ..parse import parse_html

USER_AGENT = "Mozilla/5.0 (compatible; AnswerMap/0.1; content audit research tool)"


@dataclass
class WebCrawler:
    site: str                                   # e.g. https://example.com
    include: str = "/blog/"                     # path prefix to keep
    sitemap: str | None = None                  # override sitemap URL
    lang: str | None = "en"                     # sitemap language hint (hreflang files)
    limit: int | None = None
    delay: float = 1.0
    cache_dir: Path = Path("data/cache")
    exclude: list[str] = field(default_factory=list)  # regexes on URL
    refresh: bool = False
    since: str | None = None                    # YYYY-MM-DD: only articles published on or after
    name: str = "web"

    def __post_init__(self):
        self.site = self.site.rstrip("/")
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self._robots = robotparser.RobotFileParser()
        self._robots_lines: list[str] = []
        self._last_request = 0.0
        self.log: list[str] = []

    # ---- helpers -----------------------------------------------------
    def describe(self) -> dict:
        return {"connector": "web", "site": self.site, "include": self.include,
                "sitemap": self.sitemap, "lang": self.lang, "limit": self.limit, "since": self.since}

    def _get(self, url: str) -> requests.Response | None:
        wait = self.delay - (time.time() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        try:
            r = self.session.get(url, timeout=30)
        except requests.RequestException as e:
            self.log.append(f"error {url}: {e}")
            return None
        finally:
            self._last_request = time.time()
        if r.status_code != 200:
            self.log.append(f"HTTP {r.status_code} {url}")
            return None
        return r

    def _load_robots(self) -> None:
        r = self._get(self.site + "/robots.txt")
        text = r.text if r is not None else ""
        self._robots_lines = text.splitlines()
        self._robots.parse(self._robots_lines)

    def allowed(self, url: str) -> bool:
        return self._robots.can_fetch(USER_AGENT, url)

    # ---- discovery ---------------------------------------------------
    def _sitemap_roots(self) -> list[str]:
        if self.sitemap:
            return [self.sitemap]
        roots = [l.split(":", 1)[1].strip() for l in self._robots_lines
                 if l.lower().startswith("sitemap:")]
        return roots or [self.site + "/sitemap.xml"]

    def _read_sitemap(self, url: str, seen: set[str]) -> list[tuple[str, str | None]]:
        if url in seen:
            return []
        seen.add(url)
        r = self._get(url)
        if r is None:
            return []
        soup = BeautifulSoup(r.content, "xml")
        if soup.find("sitemapindex"):
            children = [s.find("loc").get_text(strip=True) for s in soup.find_all("sitemap") if s.find("loc")]
            if self.lang:
                # multilingual sites often split sitemaps per language: keep the matching one
                lang_children = [c for c in children if re.search(rf"[/_-]{self.lang}\.xml$", c)]
                children = lang_children or children
            out = []
            for c in children:
                out.extend(self._read_sitemap(c, seen))
            return out
        out = []
        for u in soup.find_all("url"):
            loc = u.find("loc")
            if not loc:
                continue
            lastmod = u.find("lastmod")
            out.append((loc.get_text(strip=True), lastmod.get_text(strip=True) if lastmod else None))
        return out

    def _read_index_page(self) -> list[tuple[str, str | None]]:
        """Links on the blog index page: sitemaps are often incomplete."""
        index = self.site + self.include
        if not self.allowed(index):
            return []
        r = self._get(index)
        if r is None:
            return []
        soup = BeautifulSoup(r.text, "lxml")
        out = []
        for a in soup.find_all("a", href=True):
            url = urljoin(index, a["href"]).split("#")[0].split("?")[0]
            if urlparse(url).netloc == urlparse(self.site).netloc:
                out.append((url.rstrip("/"), None))
        return out

    def candidates(self) -> list[tuple[str, str | None]]:
        self._load_robots()
        urls: list[tuple[str, str | None]] = []
        seen: set[str] = set()
        for root in self._sitemap_roots():
            urls.extend(self._read_sitemap(root, seen))
        in_sitemap = {u.rstrip("/") for u, _ in urls}
        extra = [(u, m) for u, m in self._read_index_page() if u not in in_sitemap]
        if extra:
            self.log.append(f"{len({u for u, _ in extra if urlparse(u).path.startswith(self.include)})} "
                            f"article URL(s) found on the index page but missing from the sitemap")
        urls.extend(extra)
        keep = []
        prefix = self.include.rstrip("/") + "/"
        for url, lastmod in urls:
            path = urlparse(url).path
            if not path.startswith(prefix) or path.rstrip("/") == self.include.rstrip("/"):
                continue
            if any(re.search(p, url) for p in self.exclude):
                continue
            keep.append((url, lastmod))
        # de-duplicate, then most recently modified first, so a limit keeps the newest articles
        unique = list(dict.fromkeys(keep))
        unique.sort(key=lambda x: x[1] or "", reverse=True)
        if self.since:
            # modified before the date means published before it too: safe to skip without fetching
            before = [u for u in unique if u[1] and u[1][:10] < self.since]
            unique = [u for u in unique if u not in before]
            if before:
                self.log.append(f"{len(before)} article(s) last changed before {self.since}: skipped")
        return unique

    def discover(self) -> list[tuple[str, str | None]]:
        unique = self.candidates()
        return unique[: self.limit] if self.limit else unique

    # ---- fetching ----------------------------------------------------
    def _cached(self, url: str) -> str | None:
        path = self.cache_dir / (hashlib.sha1(url.encode()).hexdigest() + ".html")
        if path.exists() and not self.refresh:
            return path.read_text(encoding="utf-8")
        if not self.allowed(url):
            self.log.append(f"blocked by robots.txt: {url}")
            return None
        r = self._get(url)
        if r is None:
            return None
        r.encoding = r.encoding or r.apparent_encoding
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(r.text, encoding="utf-8")
        return r.text

    def articles(self) -> Iterator[Article]:
        n = older = 0
        for url, lastmod in (self.candidates() if self.since else self.discover()):
            if self.limit and n >= self.limit:
                break
            html = self._cached(url)
            if html is None:
                continue
            a = parse_html(html, location=url, base_url=url, source="web", lastmod=lastmod)
            if self.since and a.published and a.published < self.since:
                older += 1
                continue
            n += 1
            yield a
        if older:
            self.log.append(f"{older} article(s) published before {self.since}: skipped")
