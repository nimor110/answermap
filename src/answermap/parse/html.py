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
    if not (attrs and NOISE_PATTERN.search(attrs)):
        return False
    # some site builders tag the whole post with words like "author-jane-doe" or "category-social":
    # a container holding hundreds of words of paragraphs is the article, not a widget
    return _prose_words(el) < 300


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


def _prose_words(el) -> int:
    # paragraphs only: navigation and footers are made of list items and would skew the count
    return sum(len(p.get_text(" ").split()) for p in el.find_all("p"))


def _content_root(soup):
    """The element that holds the article text.

    Usually <main>, or the <article> inside it. Some site builders put only a small part of the
    page in <main>, or use several <article> elements, so the choice is checked against where the
    prose actually is: the candidate must hold at least half of the page's paragraph words."""
    body = soup.body or soup
    total = _prose_words(body)
    main = soup.find("main")
    cands = [main] if main else []
    cands += soup.find_all("article")
    cands = [c for c in cands if c is not None]
    if main:
        inner = main.find("article")
        if inner and len(inner.get_text()) > 0.5 * len(main.get_text()):
            cands.insert(0, inner)                    # a single <article> inside <main>: most precise
    for c in cands:
        if total == 0 or _prose_words(c) >= 0.5 * total:
            return c
    return body


def _title(soup, blocks) -> str:
    """The article's H1, checked against the page title: an H1 that shares no word with it is
    usually an icon label or a site element ("Expand More Icon"), not the headline."""
    page = _clean(soup.title.string) if soup.title and soup.title.string else ""
    og = soup.find("meta", attrs={"property": "og:title"})
    og = _clean(og["content"]) if og and og.get("content") else ""
    ref = set(re.findall(r"\w{3,}", (page + " " + og).lower()))
    cands = [b.text for b in blocks if b.kind == "heading" and b.level == 1]
    cands += [_clean(h.get_text(" ")) for h in soup.find_all("h1")]
    for c in cands:
        if c and (not ref or set(re.findall(r"\w{3,}", c.lower())) & ref):
            return c
    return og or page or (cands[0] if cands else "")


def parse_html(html: str, *, location: str, base_url: str | None = None,
               source: str = "web", lastmod: str | None = None) -> Article:
    soup = BeautifulSoup(html, "lxml")

    canonical = soup.find("link", rel="canonical")
    url = canonical.get("href") if canonical and canonical.get("href") else base_url
    html_tag = soup.find("html")
    lang = (html_tag.get("lang") or "").split("-")[0].lower() if html_tag else None
    desc = soup.find("meta", attrs={"name": "description"})
    schema_types, schema_faq = _schema(soup)

    root = _content_root(soup)

    walker = _Walker(url or base_url)
    walker.walk(root)
    walker._flush()
    walker.blocks = _drop_boilerplate_sections(walker.blocks)

    title = _title(soup, walker.blocks)

    article = Article(
        source=source, location=location, url=url, title=title,
        lang=lang or None,
        meta_description=_clean(desc["content"]) if desc and desc.get("content") else None,
        lastmod=lastmod, published=published_date(soup), blocks=walker.blocks,
        schema_types=schema_types, schema_faq=schema_faq,
    )
    return enrich(article)
