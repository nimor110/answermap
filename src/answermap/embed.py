"""Local text embeddings (free, no API key).

Uses a small static embedding model (model2vec) that runs on the CPU. Vectors
are cached in SQLite by model + text hash, so unchanged articles are never
re-embedded.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
from pathlib import Path

import numpy as np

from .models import Article

DEFAULT_MODEL = "minishlab/potion-base-32M"


def article_text(a: Article) -> str:
    """Title and headings first (they carry the topic), then the body."""
    head = ". ".join([a.title, *(h.text for h in a.headings)])
    return head + ".\n" + a.text


class Embedder:
    def __init__(self, db_path: str | Path = "data/answermap.db", model_name: str = DEFAULT_MODEL,
                 models_dir: str | Path = "data/models"):
        self.model_name = model_name
        self.models_dir = Path(models_dir)
        self._model = None
        self.db = sqlite3.connect(str(db_path))
        self.db.execute("CREATE TABLE IF NOT EXISTS embeddings (key TEXT PRIMARY KEY, vector BLOB NOT NULL)")

    def _load(self):
        if self._model is None:
            os.environ.setdefault("HF_HOME", str(self.models_dir.resolve()))
            os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
            from model2vec import StaticModel
            self._model = StaticModel.from_pretrained(self.model_name)
        return self._model

    def _key(self, text: str) -> str:
        return hashlib.sha1((self.model_name + "\n" + text).encode("utf-8")).hexdigest()

    def encode(self, texts: list[str]) -> np.ndarray:
        keys = [self._key(t) for t in texts]
        cached = {}
        for k in keys:
            row = self.db.execute("SELECT vector FROM embeddings WHERE key = ?", (k,)).fetchone()
            if row:
                cached[k] = np.frombuffer(row[0], dtype=np.float32)
        missing = [i for i, k in enumerate(keys) if k not in cached]
        if missing:
            vectors = self._load().encode([texts[i] for i in missing]).astype(np.float32)
            for i, v in zip(missing, vectors):
                cached[keys[i]] = v
                self.db.execute("INSERT OR REPLACE INTO embeddings VALUES (?, ?)", (keys[i], v.tobytes()))
            self.db.commit()
        out = np.stack([cached[k] for k in keys])
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(norms == 0, 1, norms)

    def articles(self, articles: list[Article]) -> np.ndarray:
        return self.encode([article_text(a) for a in articles])
