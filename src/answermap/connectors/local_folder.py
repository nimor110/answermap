"""Local folder of .docx / .md / .html files.

Conventions (all optional):
- Each subfolder is a cluster: `articles/amr-safety/...` -> cluster "amr-safety".
- A file whose name contains "pillar" (e.g. `PILLAR - AMR safety guide.docx`)
  is tagged role=pillar, every other file role=cluster.
- Tags inside the document win over folder conventions (Markdown front matter,
  Word document properties > Keywords: "role: pillar; cluster: x; url: https://...").
- `urls.csv` in the root folder maps files to public URLs: `file,url`.

A OneDrive or SharePoint library synced to the computer is just a local
folder, so this connector already covers that case.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from ..models import Article
from ..parse import parse_docx, parse_html, parse_markdown

SUFFIXES = {".docx", ".md", ".markdown", ".html", ".htm"}


@dataclass
class LocalFolder:
    folder: Path
    base_url: str | None = None     # used to resolve relative links in files
    name: str = "folder"

    def __post_init__(self):
        self.folder = Path(self.folder)
        self.url_map = self._load_url_map()

    def describe(self) -> dict:
        return {"connector": "folder", "folder": str(self.folder), "base_url": self.base_url}

    def _load_url_map(self) -> dict[str, str]:
        path = self.folder / "urls.csv"
        if not path.exists():
            return {}
        with path.open(encoding="utf-8-sig", newline="") as f:
            return {row["file"].strip(): row["url"].strip()
                    for row in csv.DictReader(f) if row.get("file") and row.get("url")}

    def _files(self) -> list[Path]:
        return sorted(p for p in self.folder.rglob("*")
                      if p.is_file() and p.suffix.lower() in SUFFIXES
                      and not p.name.startswith(("~$", ".")))

    def _parse(self, path: Path) -> Article:
        suffix = path.suffix.lower()
        if suffix == ".docx":
            return parse_docx(str(path))
        text = path.read_text(encoding="utf-8")
        if suffix in (".md", ".markdown"):
            return parse_markdown(text, location=str(path))
        return parse_html(text, location=str(path), base_url=self.base_url, source="file")

    def articles(self) -> Iterator[Article]:
        for path in self._files():
            article = self._parse(path)
            rel = path.relative_to(self.folder).as_posix()
            if not article.url:
                article.url = self.url_map.get(rel) or self.url_map.get(path.name)
            if "cluster" not in article.tags and path.parent != self.folder:
                article.tags["cluster"] = path.parent.relative_to(self.folder).as_posix()
            if "role" not in article.tags:
                article.tags["role"] = "pillar" if re.search(r"pillar", path.stem, re.I) else "cluster"
            if not article.title:
                article.title = path.stem
            yield article
