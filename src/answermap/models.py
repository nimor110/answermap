"""Normalized data model shared by every connector and check.

Every source (crawled page, .docx, .md, .html file) is converted into an
`Article`: an ordered list of content blocks plus metadata. Checks only ever
see this model, never the original format.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

BlockKind = Literal["heading", "paragraph", "list", "table"]


@dataclass
class Link:
    href: str
    text: str
    internal: bool = False


@dataclass
class Block:
    kind: BlockKind
    text: str = ""
    level: int = 0                      # heading level (1-6), 0 otherwise
    items: list[str] = field(default_factory=list)       # list items
    rows: list[list[str]] = field(default_factory=list)  # table cells
    links: list[Link] = field(default_factory=list)

    @property
    def word_count(self) -> int:
        if self.kind == "list":
            return sum(len(i.split()) for i in self.items)
        if self.kind == "table":
            return sum(len(c.split()) for r in self.rows for c in r)
        return len(self.text.split())


@dataclass
class Article:
    source: Literal["web", "file"]
    location: str                       # URL or file path
    url: str | None = None              # canonical / mapped public URL
    title: str = ""
    lang: str | None = None
    meta_description: str | None = None
    lastmod: str | None = None          # last modified, from the sitemap (often a bulk update date)
    published: str | None = None        # publication date found on the page, when there is one
    blocks: list[Block] = field(default_factory=list)
    schema_types: list[str] = field(default_factory=list)
    schema_faq: list[dict[str, str]] = field(default_factory=list)
    tags: dict[str, str] = field(default_factory=dict)   # role, cluster, ...
    content_type: str = "article"       # article | news (heuristic guess)
    content_type_reason: str = ""

    @property
    def id(self) -> str:
        key = self.url or self.location
        return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]

    @property
    def headings(self) -> list[Block]:
        return [b for b in self.blocks if b.kind == "heading"]

    @property
    def links(self) -> list[Link]:
        return [l for b in self.blocks for l in b.links]

    @property
    def word_count(self) -> int:
        return sum(b.word_count for b in self.blocks if b.kind != "heading")

    @property
    def text(self) -> str:
        parts: list[str] = []
        for b in self.blocks:
            if b.kind == "list":
                parts.extend(b.items)
            elif b.kind == "table":
                parts.extend(" | ".join(r) for r in b.rows)
            else:
                parts.append(b.text)
        return "\n".join(parts)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["id"] = self.id
        d["word_count"] = self.word_count
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Article":
        d = dict(d)
        d.pop("id", None)
        d.pop("word_count", None)
        blocks = []
        for b in d.pop("blocks", []):
            b = dict(b)
            b["links"] = [Link(**l) for l in b.get("links", [])]
            blocks.append(Block(**b))
        return cls(blocks=blocks, **d)
