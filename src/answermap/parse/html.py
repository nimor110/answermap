"""HTML to Article.

Works on full web pages (finds the main content, drops navigation, footers,
cookie banners and "related articles" widgets) and on HTML fragments produced
from Markdown.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, NavigableString, Tag

from ..models import Article, Block, Link
from .enrich import enrich

HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
DROP_TAGS = {"script", "style", "noscript", "svg", "nav", "header", "footer",
             "aside", "form", "button", "iframe", "template", "dialog"}
INLINE_TAGS = {"a", "span", "strong", "b", "em", "i", "u", "small", "sup",
               "sub", "code", "mark", "abbr", "time", "br", "img", "label"}
# class/id fragments that mark boilerplate widgets inside the main content
NOISE_PATTERN = re.compile(
    r"(related|breadcrumb|cookie|consent|newsletter|social|share|subscribe|"
    r"navbar|menu|sidebar|popup|modal|banner-cta|"
    r"(?:^|[-_\s])authors?(?:[-_\s]|$)|byline)", re.I)   # author boxes and bios


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _is_noise(el: Tag) -> bool:
    attrs = " ".join([el.get("id") or "", " ".join(el.get("class") or [])])
    return bool(attrs and NOISE_PATTERN.search(attrs))


class _Walker:
    def __init__(self, base_url: str | None):
        self.base_url = base_url
        self.host = urlparse(base_url).netloc.lower() if base_url else None
        self.blocks: list[Block] = []
        self._buf: list[str] = []
        self._buf_links: list[Link] = []

    # ---- links -------------------------------------------------------
    def _link(self, a: Tag) -> Link | None:
        href = (a.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            return None
        absolute = urljoin(self.base_url, href) if self.base_url else href
        parsed = urlparse(absolute)
        internal = bool(
            (self.host and parsed.netloc.lower() == self.host)
            or (not parsed.scheme and not parsed.netloc)
        )
        return Link(href=absolute, text=_clean(a.get_text(" ")), internal=internal)

    def _links_in(self, el: Tag) -> list[Link]:
        if el.name == "a":
            found = [el]
        else:
            found = el.find_all("a")
        return [l for l in (self._link(a) for a in found) if l]

    # ---- inline buffer (text sitting directly in divs) ---------------
    def _flush(self) -> None:
        text = _clean(" ".join(self._buf))
        if text:
            self.blocks.append(Block("paragraph", text=text, links=self._buf_links))
        self._buf, self._buf_links = [], []

    # ---- walk --------------------------------------------------------
    def walk(self, el: Tag) -> None:
        for child in el.children:
            if isinstance(child, NavigableString):
                if child.__class__.__name__ in ("Comment", "Doctype"):
                    continue
                if child.strip():
                    self._buf.append(str(child))
                continue
            if not isinstance(child, Tag):
                continue
            name = child.name
            if name in DROP_TAGS or _is_noise(child):
                continue
            if name in INLINE_TAGS:
                self._buf.append(child.get_text(" "))
                self._buf_links.extend(self._links_in(child))
                continue
            self._flush()
            if name in HEADINGS:
                text = _clean(child.get_text(" "))
                if text:
                    self.blocks.append(Block("heading", text=text, level=int(name[1]),
                                             links=self._links_in(child)))
            elif name == "p":
                text = _clean(child.get_text(" "))
                if text:
                    self.blocks.append(Block("paragraph", text=text,
                                             links=self._links_in(child)))
            elif name in ("ul", "ol"):
                items = [_clean(li.get_text(" ")) for li in child.find_all("li", recursive=False)]
                items = [i for i in items if i]
                if items:
                    self.blocks.append(Block("list", items=items, links=self._links_in(child)))
            elif name == "table":
                rows = []
                for tr in child.find_all("tr"):
                    cells = [_clean(c.get_text(" ")) for c in tr.find_all(["th", "td"])]
                    if any(cells):
                        rows.append(cells)
                if rows:
                    self.blocks.append(Block("table", rows=rows, links=self._links_in(child)))
            elif name in ("dl",):
                for dt in child.find_all("dt"):
                    self.blocks.append(Block("paragraph", text=_clean(dt.get_text(" "))))
            else:
                self.walk(child)
                self._flush()
        # do not flush here: inline text continues across sibling inline nodes


BOILERPLATE_HEADING = re.compile(
    r"^(related (articles|posts|content|stories)|you (may|might) also like|"
    r"more (articles|posts|from)|recommended (articles|reading)|latest (news|articles)|"
    r"share this|subscribe|sign up|about the authors?|meet the authors?|written by)", re.I)


def _drop_boilerplate_sections(blocks: list[Block]) -> list[Block]:
    """Remove widget sections such as 'Related articles' (heading + its content)."""
    out: list[Block] = []
    skip_level: int | None = None
    for b in blocks:
        if b.kind == "heading":
            if skip_level is not None and b.level <= skip_level:
                skip_level = None
            if skip_level is None and BOILERPLATE_HEADING.match(b.text):
                skip_level = b.level
                continue
        if skip_level is None:
            out.append(b)
    return out


def _schema(soup: BeautifulSoup) -> tuple[list[str], list[dict[str, str]]]:
    types: list[str] = []
    faq: list[dict[str, str]] = []

    def visit(node):
        if isinstance(node, list):
            for n in node:
                visit(n)
        elif isinstance(node, dict):
            t = node.get("@type")
            for tt in (t if isinstance(t, list) else [t]):
                if isinstance(tt, str) and tt not in types:
                    types.append(tt)
            if t == "Question" or (isinstance(t, list) and "Question" in t):
                ans = node.get("acceptedAnswer") or {}
                if isinstance(ans, list):
                    ans = ans[0] if ans else {}
                faq.append({"q": _clean(str(node.get("name", ""))),
                            "a": _clean(BeautifulSoup(str(ans.get("text", "")), "lxml").get_text(" "))})
            for v in node.values():
                if isinstance(v, (dict, list)):
                    visit(v)

    for s in soup.find_all("script", type="application/ld+json"):
        try:
            visit(json.loads(s.string or s.get_text() or "null"))
        except (json.JSONDecodeError, TypeError):
            continue
    return types, faq


DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")


def published_date(soup: BeautifulSoup) -> str | None:
    """Publication date: schema.org datePublished, then meta tags, then a <time> element."""
    found = []

    def visit(node):
        if isinstance(node, list):
            for n in node:
                visit(n)
        elif isinstance(node, dict):
            if isinstance(node.get("datePublished"), str):
                found.append(node["datePublished"])
            for v in node.values():
                if isinstance(v, (dict, list)):
                    visit(v)

    for s in soup.find_all("script", type="application/ld+json"):
        try:
            visit(json.loads(s.string or s.get_text() or "null"))
        except (json.JSONDecodeError, TypeError):
            continue
    for attrs in ({"property": "article:published_time"}, {"name": "article:published_time"},
                  {"itemprop": "datePublished"}, {"name": "date"}, {"name": "publish-date"}):
        m = soup.find("meta", attrs=attrs)
        if m and m.get("content"):
            found.append(m["content"])
    t = soup.find("time", attrs={"datetime": True})
    if t:
        found.append(t["datetime"])
    for f in found:
        m = DATE.search(f)
        if m:
            return m.group(1)
    return None


def parse_html(html: str, *, location: str, base_url: str | None = None,
               source: str = "web", lastmod: str | None = None) -> Article:
    soup = BeautifulSoup(html, "lxml")

    canonical = soup.find("link", rel="canonical")
    url = canonical.get("href") if canonical and canonical.get("href") else base_url
    html_tag = soup.find("html")
    lang = (html_tag.get("lang") or "").split("-")[0].lower() if html_tag else None
    desc = soup.find("meta", attrs={"name": "description"})
    schema_types, schema_faq = _schema(soup)

    root = soup.find("main") or soup.find("article") or soup.body or soup
    # prefer a single <article> inside <main> when present
    inner = root.find("article") if root.name == "main" else None
    if inner and len(inner.get_text()) > 0.5 * len(root.get_text()):
        root = inner

    walker = _Walker(url or base_url)
    walker.walk(root)
    walker._flush()
    walker.blocks = _drop_boilerplate_sections(walker.blocks)

    title = ""
    h1 = next((b for b in walker.blocks if b.kind == "heading" and b.level == 1), None)
    if h1:
        title = h1.text
    elif soup.title and soup.title.string:
        title = _clean(soup.title.string)

    article = Article(
        source=source, location=location, url=url, title=title,
        lang=lang or None,
        meta_description=_clean(desc["content"]) if desc and desc.get("content") else None,
        lastmod=lastmod, published=published_date(soup), blocks=walker.blocks,
        schema_types=schema_types, schema_faq=schema_faq,
    )
    return enrich(article)
