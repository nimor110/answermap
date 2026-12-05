"""Search results with AI Overviews, through a SERP API (no direct scraping of Google).

SerpApi is built in (free plan: 250 searches a month). Reading an AI Overview
often costs a second search, so every result is cached in SQLite and a budget
caps how many searches a run may spend. DataForSEO or others can be added as
another class with the same `search()` method.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import requests

from .llm import load_env


class SerpError(RuntimeError):
    pass


class BudgetExceeded(SerpError):
    pass


def domain_of(url: str) -> str:
    return urlparse(url or "").netloc.lower().removeprefix("www.")


def is_google(domain: str) -> bool:
    """Links back to Google itself (search refinements) are not sources."""
    return domain == "google.com" or domain.startswith("google.") or domain.endswith(".google.com")


def _clean(text: str) -> str:
    text = re.sub(r"\[Highlight (start|end)\]", "", text or "")
    return re.sub(r"\s+", " ", text).strip()


def parse_ai_overview(aio: dict) -> dict:
    lines = []
    for b in aio.get("text_blocks", []) or []:
        t = b.get("type")
        if t in ("paragraph", "heading"):
            lines.append(_clean(b.get("snippet", "")))
        elif t == "list":
            lines.extend("- " + _clean(i.get("snippet", "")) for i in b.get("list", []))
        elif t == "table":
            lines.extend(" | ".join(_clean(c) for c in row) for row in b.get("table", []))
        elif b.get("snippet"):
            lines.append(_clean(b["snippet"]))
    refs = [{"index": r.get("index"), "title": r.get("title", ""), "link": r.get("link", ""),
             "domain": domain_of(r.get("link", "")), "source": r.get("source", "")}
            for r in aio.get("references", []) or []]
    refs = [r for r in refs if not is_google(r["domain"])]
    return {"present": True, "loaded": bool(lines or refs), "text": "\n".join(l for l in lines if l),
            "references": refs}


@dataclass
class SerpApi:
    db_path: str | Path = "data/answermap.db"
    gl: str = "us"
    hl: str = "en"
    budget: int = 50          # max searches this object may spend
    name: str = "serpapi"

    def __post_init__(self):
        load_env()
        self.key = os.environ.get("SERPAPI_API_KEY", "")
        if not self.key:
            raise SerpError("SERPAPI_API_KEY is missing: add it to the .env file")
        self.db = sqlite3.connect(str(self.db_path))
        self.db.execute("CREATE TABLE IF NOT EXISTS serp_cache (key TEXT PRIMARY KEY, query TEXT, "
                        "params TEXT, data TEXT NOT NULL, fetched_at REAL)")
        self.used = 0
        self.cached = 0

    def _key(self, q: str) -> str:
        return hashlib.sha1(f"{self.name}|{self.gl}|{self.hl}|{q.lower().strip()}".encode()).hexdigest()

    def _get(self, params: dict) -> dict:
        if self.used >= self.budget:
            raise BudgetExceeded(f"search budget of {self.budget} reached")
        self.used += 1
        r = requests.get("https://serpapi.com/search.json", params={**params, "api_key": self.key}, timeout=90)
        data = r.json()
        if r.status_code != 200 or data.get("error"):
            raise SerpError(f"{r.status_code}: {data.get('error', r.text[:200])}")
        return data

    def cached_result(self, q: str) -> dict | None:
        row = self.db.execute("SELECT data FROM serp_cache WHERE key = ?", (self._key(q),)).fetchone()
        return json.loads(row[0]) if row else None

    def search(self, q: str, refresh: bool = False) -> dict:
        if not refresh and (hit := self.cached_result(q)):
            self.cached += 1
            return hit
        data = self._get({"engine": "google", "q": q, "gl": self.gl, "hl": self.hl})
        aio_raw = data.get("ai_overview")
        aio = {"present": False, "loaded": False, "text": "", "references": []}
        if aio_raw:
            if aio_raw.get("page_token") and not aio_raw.get("text_blocks"):
                try:
                    more = self._get({"engine": "google_ai_overview", "page_token": aio_raw["page_token"]})
                    aio_raw = more.get("ai_overview") or {}
                except BudgetExceeded:
                    raise
                except SerpError:
                    aio_raw = {}
                aio = parse_ai_overview(aio_raw) if aio_raw else {**aio, "present": True}
            else:
                aio = parse_ai_overview(aio_raw)
        result = {
            "query": q, "gl": self.gl, "hl": self.hl, "fetched_at": time.strftime("%Y-%m-%d %H:%M"),
            "ai_overview": aio,
            "organic": [{"position": o.get("position"), "title": o.get("title", ""), "link": o.get("link", ""),
                         "domain": domain_of(o.get("link", "")), "source": o.get("source", ""),
                         "snippet": o.get("snippet", "")} for o in data.get("organic_results", [])[:10]],
            "related_questions": [x.get("question") for x in data.get("related_questions", []) if x.get("question")],
            "related_searches": [x.get("query") for x in data.get("related_searches", []) if x.get("query")],
        }
        self.db.execute("INSERT OR REPLACE INTO serp_cache VALUES (?,?,?,?,?)",
                        (self._key(q), q, json.dumps({"gl": self.gl, "hl": self.hl}),
                         json.dumps(result, ensure_ascii=False), time.time()))
        self.db.commit()
        return result

    def searches_left(self) -> int | None:
        try:
            r = requests.get("https://serpapi.com/account.json", params={"api_key": self.key}, timeout=30)
            return r.json().get("total_searches_left")
        except (requests.RequestException, ValueError):
            return None
