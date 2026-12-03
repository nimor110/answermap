"""SQLite storage: every run is kept, so results can be compared over time."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .checks import CheckResult
from .models import Article

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    label TEXT,
    source TEXT NOT NULL            -- JSON: connector settings
);
CREATE TABLE IF NOT EXISTS articles (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    article_id TEXT NOT NULL,
    url TEXT, title TEXT, lang TEXT, content_type TEXT,
    word_count INTEGER, lastmod TEXT,
    included INTEGER NOT NULL DEFAULT 1,
    exclude_reason TEXT,
    data TEXT NOT NULL,             -- JSON: full normalized article
    PRIMARY KEY (run_id, article_id)
);
CREATE TABLE IF NOT EXISTS checks (
    run_id INTEGER NOT NULL,
    article_id TEXT NOT NULL,
    criterion TEXT NOT NULL,
    status TEXT NOT NULL,
    score INTEGER,
    evidence TEXT NOT NULL,         -- JSON list
    details TEXT NOT NULL,          -- JSON object
    PRIMARY KEY (run_id, article_id, criterion)
);
CREATE TABLE IF NOT EXISTS judgments (
    run_id INTEGER NOT NULL,
    article_id TEXT NOT NULL,
    model TEXT,
    data TEXT NOT NULL,             -- JSON: topic, stage, intent, entities, criteria scores
    PRIMARY KEY (run_id, article_id)
);
CREATE TABLE IF NOT EXISTS audits (
    run_id INTEGER NOT NULL,
    kind TEXT NOT NULL,             -- "topic:<id>" or "brand"
    data TEXT NOT NULL,
    PRIMARY KEY (run_id, kind)
);
CREATE TABLE IF NOT EXISTS maps (
    run_id INTEGER PRIMARY KEY,
    data TEXT NOT NULL              -- JSON: clusters, links, suggestions, cannibalization
);
CREATE TABLE IF NOT EXISTS summaries (
    run_id INTEGER NOT NULL,
    article_id TEXT NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (run_id, article_id)
);
"""


class Store:
    def __init__(self, path: str | Path = "data/answermap.db"):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def new_run(self, source: dict, label: str | None = None) -> int:
        cur = self.db.execute(
            "INSERT INTO runs (created_at, label, source) VALUES (?, ?, ?)",
            (datetime.now(timezone.utc).isoformat(timespec="seconds"), label, json.dumps(source)))
        self.db.commit()
        return cur.lastrowid

    def latest_run(self) -> int | None:
        row = self.db.execute("SELECT MAX(id) AS id FROM runs").fetchone()
        return row["id"] if row else None

    def runs(self) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT r.*, COUNT(a.article_id) AS n FROM runs r LEFT JOIN articles a ON a.run_id = r.id "
            "GROUP BY r.id ORDER BY r.id").fetchall()

    def add_article(self, run_id: int, a: Article, included: bool = True, reason: str | None = None):
        self.db.execute(
            "INSERT OR REPLACE INTO articles VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (run_id, a.id, a.url, a.title, a.lang, a.content_type, a.word_count, a.lastmod,
             int(included), reason, json.dumps(a.to_dict(), ensure_ascii=False)))

    def articles(self, run_id: int, only_included: bool = True) -> list[Article]:
        q = "SELECT data FROM articles WHERE run_id = ?" + (" AND included = 1" if only_included else "")
        return [Article.from_dict(json.loads(r["data"])) for r in self.db.execute(q, (run_id,))]

    def article_rows(self, run_id: int) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM articles WHERE run_id = ? ORDER BY title", (run_id,)).fetchall()

    def save_checks(self, run_id: int, article_id: str, results: list[CheckResult], summary: dict):
        self.db.executemany(
            "INSERT OR REPLACE INTO checks VALUES (?,?,?,?,?,?,?)",
            [(run_id, article_id, r.criterion, r.status, r.score,
              json.dumps(r.evidence, ensure_ascii=False), json.dumps(r.details, ensure_ascii=False))
             for r in results])
        self.db.execute("INSERT OR REPLACE INTO summaries VALUES (?,?,?)",
                        (run_id, article_id, json.dumps(summary, ensure_ascii=False)))

    def checks(self, run_id: int) -> dict[str, dict[str, dict]]:
        out: dict[str, dict[str, dict]] = {}
        for r in self.db.execute("SELECT * FROM checks WHERE run_id = ?", (run_id,)):
            out.setdefault(r["article_id"], {})[r["criterion"]] = {
                "status": r["status"], "score": r["score"],
                "evidence": json.loads(r["evidence"]), "details": json.loads(r["details"])}
        return out

    def summaries(self, run_id: int) -> dict[str, dict]:
        return {r["article_id"]: json.loads(r["data"])
                for r in self.db.execute("SELECT * FROM summaries WHERE run_id = ?", (run_id,))}

    def save_judgment(self, run_id: int, article_id: str, data: dict):
        self.db.execute("INSERT OR REPLACE INTO judgments VALUES (?,?,?,?)",
                        (run_id, article_id, data.get("model"), json.dumps(data, ensure_ascii=False)))
        self.db.commit()

    def judgments(self, run_id: int) -> dict[str, dict]:
        return {r["article_id"]: json.loads(r["data"])
                for r in self.db.execute("SELECT * FROM judgments WHERE run_id = ?", (run_id,))}

    def save_audit(self, run_id: int, kind: str, data: dict):
        self.db.execute("INSERT OR REPLACE INTO audits VALUES (?,?,?)",
                        (run_id, kind, json.dumps(data, ensure_ascii=False)))
        self.db.commit()

    def get_audit(self, run_id: int, kind: str) -> dict | None:
        row = self.db.execute("SELECT data FROM audits WHERE run_id = ? AND kind = ?", (run_id, kind)).fetchone()
        return json.loads(row["data"]) if row else None

    def audits(self, run_id: int) -> dict[str, dict]:
        return {r["kind"]: json.loads(r["data"])
                for r in self.db.execute("SELECT * FROM audits WHERE run_id = ?", (run_id,))}

    def save_map(self, run_id: int, data: dict):
        self.db.execute("INSERT OR REPLACE INTO maps VALUES (?, ?)", (run_id, json.dumps(data, ensure_ascii=False)))
        self.db.commit()

    def get_map(self, run_id: int) -> dict | None:
        row = self.db.execute("SELECT data FROM maps WHERE run_id = ?", (run_id,)).fetchone()
        return json.loads(row["data"]) if row else None

    def commit(self):
        self.db.commit()
