"""Markdown to Article (optional YAML front matter for url, title, role, cluster)."""

from __future__ import annotations

import re

import yaml
from markdown_it import MarkdownIt

from ..models import Article
from .html import parse_html

FRONT_MATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)

_md = MarkdownIt("commonmark").enable("table")


def parse_markdown(text: str, *, location: str) -> Article:
    meta: dict = {}
    m = FRONT_MATTER.match(text)
    if m:
        try:
            meta = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError:
            meta = {}
        text = text[m.end():]
    html = "<html><body>" + _md.render(text) + "</body></html>"
    url = meta.get("url")
    article = parse_html(html, location=location, base_url=url, source="file")
    article.url = url
    if meta.get("title"):
        article.title = str(meta["title"])
    if meta.get("lang"):
        article.lang = str(meta["lang"])
    for key in ("role", "cluster", "stage", "intent"):
        if meta.get(key):
            article.tags[key] = str(meta[key])
    return article
