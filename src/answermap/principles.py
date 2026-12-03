"""Loads the principles file (the editable scoring guide)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

VALID_METHODS = {"code", "llm", "code+llm"}
VALID_EVIDENCE = {"established_practice", "external_study", "hypothesis"}


@dataclass
class Criterion:
    id: str
    name: str
    method: str
    scale: dict[int, str]
    weights: dict[str, float]
    evidence_level: str
    source: str = ""
    description: str = ""
    fix: str = ""
    needs: list[str] = field(default_factory=list)
    applies_to: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)

    def weight_for(self, tags: dict[str, str]) -> float:
        w = float(self.weights.get("default", 1.0))
        role = tags.get("role")
        if role and role in self.weights:
            w = float(self.weights[role])
        stage = tags.get("stage")
        if stage and stage in self.weights:
            w = float(self.weights[stage])
        return w


@dataclass
class Principles:
    criteria: list[Criterion]
    scale_max: int = 2
    observations: list[dict] = field(default_factory=list)
    map_settings: dict[str, Any] = field(default_factory=dict)

    def get(self, cid: str) -> Criterion:
        for c in self.criteria:
            if c.id == cid:
                return c
        raise KeyError(cid)


def load_principles(path: str | Path = "principles.yaml") -> Principles:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    criteria = []
    for raw in data.get("criteria", []):
        method = raw.get("method", "code")
        if method not in VALID_METHODS:
            raise ValueError(f"{raw.get('id')}: unknown method '{method}'")
        ev = raw.get("evidence_level", "hypothesis")
        if ev not in VALID_EVIDENCE:
            raise ValueError(f"{raw.get('id')}: unknown evidence_level '{ev}'")
        criteria.append(Criterion(
            id=raw["id"], name=raw.get("name", raw["id"]), method=method,
            scale={int(k): v for k, v in (raw.get("scale") or {}).items()},
            weights=raw.get("weights") or {"default": 1.0},
            evidence_level=ev, source=raw.get("source", ""),
            description=(raw.get("description") or "").strip(),
            fix=raw.get("fix", ""), needs=raw.get("needs") or [],
            applies_to=raw.get("applies_to") or [], params=raw.get("params") or {},
        ))
    return Principles(criteria=criteria, scale_max=int(data.get("scale_max", 2)),
                      observations=data.get("observations") or [],
                      map_settings=data.get("map") or {})
