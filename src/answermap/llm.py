"""LLM providers, behind one small interface.

Any provider returns parsed JSON for a (system, user, schema) request. Calls
are cached in SQLite: the same request is never paid for twice. Swapping
Gemini for Claude (or another model) means adding a class here, nothing else.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import requests


def load_env(path: str | Path = ".env") -> None:
    """Minimal .env loader (KEY=value lines). Existing environment variables win."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$", line)
        if m and m.group(2) and m.group(1) not in os.environ:
            os.environ[m.group(1)] = m.group(2).strip('"').strip("'")


class LLMError(RuntimeError):
    pass


@dataclass
class Usage:
    requests: int = 0
    cached: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    models: dict[str, int] = field(default_factory=dict)


class Provider(Protocol):
    name: str
    usage: Usage

    def json(self, system: str, user: str, schema: dict, *, tag: str = "") -> tuple[dict, str]:
        """Return (parsed JSON, model actually used)."""
        ...


class Cache:
    def __init__(self, db_path: str | Path):
        self.db = sqlite3.connect(str(db_path))
        self.db.execute("CREATE TABLE IF NOT EXISTS llm_cache (key TEXT PRIMARY KEY, model TEXT, "
                        "response TEXT NOT NULL, created_at REAL)")

    @staticmethod
    def key(*parts: str) -> str:
        return hashlib.sha1("\n\x00".join(parts).encode("utf-8")).hexdigest()

    def get(self, key: str) -> tuple[dict, str] | None:
        row = self.db.execute("SELECT response, model FROM llm_cache WHERE key = ?", (key,)).fetchone()
        return (json.loads(row[0]), row[1]) if row else None

    def put(self, key: str, model: str, response: dict) -> None:
        self.db.execute("INSERT OR REPLACE INTO llm_cache VALUES (?,?,?,?)",
                        (key, model, json.dumps(response, ensure_ascii=False), time.time()))
        self.db.commit()


def _to_gemini_schema(schema: Any) -> Any:
    """Gemini accepts an OpenAPI subset: drop keys it does not support."""
    if isinstance(schema, dict):
        return {k: _to_gemini_schema(v) for k, v in schema.items()
                if k not in ("additionalProperties", "$schema", "title", "default")}
    if isinstance(schema, list):
        return [_to_gemini_schema(v) for v in schema]
    return schema


class Gemini:
    """Google Gemini through the REST API (works with the free tier of AI Studio)."""

    name = "gemini"
    URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    def __init__(self, models: list[str] | None = None, cache: Cache | None = None,
                 min_interval: float = 4.0, max_retries: int = 3, timeout: int = 90):
        load_env()
        self.key = os.environ.get("GEMINI_API_KEY", "")
        if not self.key:
            raise LLMError("GEMINI_API_KEY is missing: add it to the .env file")
        # a model chosen on purpose (for example to compare models) gets its own cache entries
        self.pinned = ",".join(models) if models else ""
        self.models = models or ["gemini-flash-latest", "gemini-flash-lite-latest",
                                 "gemini-3.1-flash-lite", "gemini-2.5-flash-lite"]
        self.cache = cache
        self.min_interval = min_interval     # seconds between calls (free tier rate limits)
        self.max_retries = max_retries
        self.timeout = timeout
        self.usage = Usage()
        self._last = 0.0
        self._unavailable: set[str] = set()
        self._busy_strikes: dict[str, int] = {}

    def _call(self, model: str, system: str, user: str, schema: dict) -> dict:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                                 "responseSchema": _to_gemini_schema(schema)},
        }
        wait = self.min_interval - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()
        r = requests.post(self.URL.format(model=model), headers={"x-goog-api-key": self.key},
                          json=body, timeout=self.timeout)
        if r.status_code != 200:
            try:
                err = r.json().get("error", {})
            except ValueError:
                err = {}
            raise LLMError(f"{r.status_code} {err.get('status', '')}: {err.get('message', r.text[:200])}")
        data = r.json()
        meta = data.get("usageMetadata", {})
        self.usage.input_tokens += meta.get("promptTokenCount", 0)
        self.usage.output_tokens += meta.get("candidatesTokenCount", 0) + meta.get("thoughtsTokenCount", 0)
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text)
        except (KeyError, IndexError, json.JSONDecodeError) as e:
            raise LLMError(f"unexpected response: {e}")

    def json(self, system: str, user: str, schema: dict, *, tag: str = "") -> tuple[dict, str]:
        key = Cache.key(self.name + (":" + self.pinned if self.pinned else ""), tag, system, user,
                        json.dumps(schema, sort_keys=True))
        if self.cache and (hit := self.cache.get(key)):
            self.usage.cached += 1
            return hit
        last_error: Exception | None = None
        for _round in range(2):                      # second round: everything was busy, try again
            for model in self.models:
                if model in self._unavailable:
                    continue
                for attempt in range(self.max_retries):
                    try:
                        result = self._call(model, system, user, schema)
                        self.usage.requests += 1
                        self.usage.models[model] = self.usage.models.get(model, 0) + 1
                        if self.cache:
                            self.cache.put(key, model, result)
                        return result, model
                    except requests.RequestException as e:   # timeout: model is slow, move on
                        last_error = e
                        self._busy_strikes[model] = self._busy_strikes.get(model, 0) + 1
                        break
                    except LLMError as e:
                        last_error = e
                        msg = str(e)
                        if msg.startswith(("400", "403", "404")):
                            self._unavailable.add(model)     # will never work in this run
                            break
                        if msg.startswith("503"):             # overloaded: fall back quickly
                            self._busy_strikes[model] = self._busy_strikes.get(model, 0) + 1
                            break
                        time.sleep(min(60, 10 * 2 ** attempt))  # 429 rate limit: wait and retry
                # a model that keeps failing is skipped for the rest of the run
                if self._busy_strikes.get(model, 0) >= 3 and model != self.models[-1]:
                    self._unavailable.add(model)
            time.sleep(20)
        raise LLMError(f"all models failed, last error: {last_error}")


def get_provider(name: str = "gemini", db_path: str | Path = "data/answermap.db",
                 models: list[str] | None = None) -> Provider:
    cache = Cache(db_path)
    if name == "gemini":
        return Gemini(models=models, cache=cache)
    raise LLMError(f"unknown provider '{name}'")
