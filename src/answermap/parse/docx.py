"""Word (.docx) to Article.

Headings come from Word heading styles, lists from list styles or numbering,
links from real hyperlinks. Tags (role, cluster) can be stored in the document
properties: Keywords field such as "role: pillar; cluster: amr-safety".
"""

from __future__ import annotations

import re

import docx
from docx.document import Document as _Doc
from docx.table import Table
from docx.text.paragraph import Paragraph

from ..models import Article, Block, Link
from .enrich import enrich


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _heading_level(p: Paragraph) -> int:
    style = (p.style.name if p.style is not None else "") or ""
    if style == "Title":
        return 1
    m = re.match(r"(Heading|Titolo|Overskrift|Überschrift)\s*(\d)", style, re.I)
    return int(m.group(2)) if m else 0


def _is_list(p: Paragraph) -> bool:
    style = (p.style.name if p.style is not None else "") or ""
    if "List" in style or "Elenco" in style:
        return True
    ppr = p._p.pPr
    return ppr is not None and ppr.numPr is not None


def _links(p: Paragraph) -> list[Link]:
    out = []
    for h in getattr(p, "hyperlinks", []):
        url = h.url or ""
        if url:
            out.append(Link(href=url, text=_clean(h.text), internal=False))
    return out


def _iter_body(document: _Doc):
    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            yield Paragraph(child, document)
        elif tag == "tbl":
            yield Table(child, document)


def parse_tags(keywords: str) -> dict[str, str]:
    tags = {}
    for part in re.split(r"[;,\n]", keywords or ""):
        if ":" in part:
            k, v = part.split(":", 1)
            if k.strip() and v.strip():
                tags[k.strip().lower()] = v.strip()
    return tags


def parse_docx(path: str) -> Article:
    document = docx.Document(path)
    blocks: list[Block] = []
    pending_list: Block | None = None

    def close_list():
        nonlocal pending_list
        if pending_list and pending_list.items:
            blocks.append(pending_list)
        pending_list = None

    for item in _iter_body(document):
        if isinstance(item, Table):
            close_list()
            rows = [[_clean(c.text) for c in r.cells] for r in item.rows]
            rows = [r for r in rows if any(r)]
            if rows:
                blocks.append(Block("table", rows=rows))
            continue
        text = _clean(item.text)
        if not text:
            continue
        level = _heading_level(item)
        if level:
            close_list()
            blocks.append(Block("heading", text=text, level=level, links=_links(item)))
        elif _is_list(item):
            if pending_list is None:
                pending_list = Block("list")
            pending_list.items.append(text)
            pending_list.links.extend(_links(item))
        else:
            close_list()
            blocks.append(Block("paragraph", text=text, links=_links(item)))
    close_list()

    props = document.core_properties
    tags = parse_tags(props.keywords or "")
    title = props.title or next((b.text for b in blocks if b.kind == "heading" and b.level == 1), "")
    article = Article(source="file", location=path, url=tags.pop("url", None),
                      title=title, blocks=blocks, tags=tags,
                      lang=(props.language or "").split("-")[0].lower() or None)
    return enrich(article)
