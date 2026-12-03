"""LLM judgement: the criteria that need reading comprehension.

One call per article returns topic, buyer journey stage, intent, entities and
a 0-2 score with a quoted piece of evidence for every LLM criterion. Quotes
are checked against the article text: a quote that cannot be found is flagged,
so invented evidence is visible instead of hidden.
"""

from __future__ import annotations

import re

from .checks import CheckResult
from .llm import Provider
from .models import Article
from .principles import Principles

PROMPT_VERSION = "judge-v1"
MAX_WORDS = 4500

SYSTEM = """You are a careful editorial auditor for B2B blog content. You assess how ready an
article is for classic search and for AI answers (Google AI Overviews, ChatGPT, Perplexity).

Rules:
- Score each criterion strictly with its 0/1/2 scale. When unsure, choose the lower score.
- "evidence" must be an exact quote from the article of at most 25 words, copied character by
  character, or the text "none found" when the criterion is about something missing.
- "reason" is one or two plain sentences explaining the score.
- Never rewrite the article and never invent facts about it.
- Write in English. Do not use em dashes or en dashes; use commas or full stops instead.
- Stage: awareness (learning about a problem or concept), consideration (comparing approaches or
  solutions), decision (choosing a vendor or product, pricing, implementation with a specific product).
- Intent: informational, comparative or commercial."""


def render(a: Article, max_words: int = MAX_WORDS) -> str:
    """Compact text version of the article that keeps the structure visible."""
    out, words = [], 0
    for b in a.blocks:
        if b.kind == "heading":
            line = "#" * b.level + " " + b.text
        elif b.kind == "list":
            line = "\n".join("- " + i for i in b.items)
        elif b.kind == "table":
            line = "\n".join("| " + " | ".join(r) + " |" for r in b.rows)
        else:
            line = b.text
        if b.links:
            line += "  [links: " + ", ".join(l.text or l.href for l in b.links[:5]) + "]"
        out.append(line)
        words += b.word_count
        if words > max_words:
            out.append("[... article truncated ...]")
            break
    return "\n\n".join(out)


BATCH_CRITERIA = {"title_clarity"}   # judged across all articles at once, see judge_titles()


def criteria_for_llm(principles: Principles, available_data: set[str]) -> list:
    return [c for c in principles.criteria
            if c.method in ("llm", "code+llm") and c.id not in BATCH_CRITERIA
            and not [n for n in c.needs if n not in available_data]]


TITLE_SYSTEM = """You review the titles of a company blog. For each title, score how specific and descriptive
it is, using the scale given, and taking the other titles into account: a title that could be swapped
with another article's title is not specific. Give a one sentence reason and, when the score is below 2,
one better title that keeps the article's subject. Write in English. Do not use em dashes or en dashes."""


def judge_titles(provider: Provider, articles: list[Article], principles: Principles,
                 judgments: dict[str, dict]) -> dict[str, dict]:
    try:
        c = principles.get("title_clarity")
    except KeyError:
        return {}
    scale = "; ".join(f"{k} = {v}" for k, v in sorted(c.scale.items()))
    lines = [f"- id: {a.id} | title: {a.title} | about: {judgments.get(a.id, {}).get('topic', '')}" for a in articles]
    schema = {"type": "object", "properties": {"titles": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "score": {"type": "integer", "description": "0, 1 or 2"},
        "reason": {"type": "string"}, "better_title": {"type": "string"}},
        "required": ["id", "score", "reason", "better_title"]}}}, "required": ["titles"]}
    raw, model = provider.json(TITLE_SYSTEM, f"SCALE: {scale}\n\nTITLES:\n" + "\n".join(lines), schema, tag="titles-v1")
    by_id = {a.id: a for a in articles}
    out = {}
    for t in raw.get("titles", []):
        a = by_id.get(t.get("id"))
        if not a:
            continue
        score = max(0, min(2, int(t.get("score", 0))))
        reason = _no_dashes(t.get("reason", ""))
        better = _no_dashes(t.get("better_title", "")).strip()
        if better and score < 2:
            reason += f" Possible title: \"{better}\"."
        out[a.id] = {"score": score, "evidence": a.title, "quote_verified": True, "reason": reason, "model": model}
    return out


def build_request(a: Article, principles: Principles, code_results: dict[str, CheckResult],
                  available_data: set[str] | None = None) -> tuple[str, dict]:
    crit = criteria_for_llm(principles, available_data or set())
    lines = []
    for c in crit:
        scale = "; ".join(f"{k} = {v}" for k, v in sorted(c.scale.items()))
        line = f"- id: {c.id}\n  name: {c.name}\n  what it means: {c.description}\n  scale: {scale}"
        r = code_results.get(c.id)
        if c.method == "code+llm" and r is not None and r.score is not None:
            line += f"\n  automatic pre-check (may be wrong, verify it): score {r.score}; " + " ".join(r.evidence)
        lines.append(line)
    user = (f"ARTICLE TITLE: {a.title}\nURL: {a.url}\n\nCRITERIA TO SCORE:\n" + "\n".join(lines) +
            f"\n\nARTICLE:\n{render(a)}")
    ids = [c.id for c in crit]
    schema = {
        "type": "object",
        "properties": {
            "topic": {"type": "string", "description": "main topic in 3 to 8 words"},
            "subtopics": {"type": "array", "items": {"type": "string"}, "description": "up to 8 subtopics"},
            "entities": {"type": "array", "items": {"type": "string"}, "description": "up to 10 key concepts, technologies, standards, products"},
            "stage": {"type": "string", "enum": ["awareness", "consideration", "decision"]},
            "intent": {"type": "string", "enum": ["informational", "comparative", "commercial"]},
            "scope": {"type": "string", "enum": ["broad_overview", "focused"],
                      "description": "broad_overview if the article could serve as a pillar page for its topic"},
            "criteria": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "enum": ids},
                        "score": {"type": "integer", "description": "0, 1 or 2"},
                        "evidence": {"type": "string"},
                        "reason": {"type": "string"},
                    },
                    "required": ["id", "score", "evidence", "reason"],
                },
            },
        },
        "required": ["topic", "subtopics", "entities", "stage", "intent", "scope", "criteria"],
    }
    return user, schema


def _norm(s: str) -> str:
    s = s.lower().replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"[^a-z0-9%]+", " ", s).strip()


def _no_dashes(s: str) -> str:
    return re.sub(r"\s*[—–]\s*", ", ", s)


def clean(raw: dict, a: Article, principles: Principles) -> dict:
    valid = {c.id for c in principles.criteria}
    body = _norm(a.title + " " + a.text)
    crit = {}
    for item in raw.get("criteria", []):
        cid = item.get("id")
        if cid not in valid or cid in crit:
            continue
        evidence = _no_dashes(str(item.get("evidence", "")).strip().strip('"'))
        quote_found = evidence.lower() == "none found" or (_norm(evidence) and _norm(evidence) in body)
        crit[cid] = {
            "score": max(0, min(2, int(item.get("score", 0)))),
            "evidence": evidence,
            "quote_verified": bool(quote_found),
            "reason": _no_dashes(str(item.get("reason", "")).strip()),
        }
    return {
        "topic": _no_dashes(raw.get("topic", "")),
        "subtopics": [_no_dashes(s) for s in raw.get("subtopics", [])][:8],
        "entities": [_no_dashes(s) for s in raw.get("entities", [])][:10],
        "stage": raw.get("stage"),
        "intent": raw.get("intent"),
        "scope": raw.get("scope"),
        "criteria": crit,
    }


def judge_article(provider: Provider, a: Article, principles: Principles,
                  code_results: dict[str, CheckResult], available_data: set[str] | None = None) -> dict:
    user, schema = build_request(a, principles, code_results, available_data)
    raw, model = provider.json(SYSTEM, user, schema, tag=PROMPT_VERSION)
    out = clean(raw, a, principles)
    out["model"] = model
    out["prompt_version"] = PROMPT_VERSION
    return out


# ---------------------------------------------------------------------------
# cluster naming

NAMING_SYSTEM = """You name topic clusters of a company blog. For each cluster give a short, specific
name (2 to 5 words, the way a content strategist would label it) and one sentence describing what
the cluster covers. Write in English. Do not use em dashes or en dashes."""


def name_clusters(provider: Provider, content_map: dict) -> dict[int, dict]:
    titles = {n["id"]: n["title"] for n in content_map["nodes"]}
    groups = [c for c in content_map["clusters"] if c["size"] > 1]
    if not groups:
        return {}
    user = "CLUSTERS:\n" + "\n\n".join(
        f"cluster {c['id']}:\n" + "\n".join("- " + titles[m] for m in c["members"]) for c in groups)
    schema = {"type": "object", "properties": {"clusters": {"type": "array", "items": {
        "type": "object",
        "properties": {"id": {"type": "integer"}, "name": {"type": "string"}, "description": {"type": "string"}},
        "required": ["id", "name", "description"]}}}, "required": ["clusters"]}
    raw, model = provider.json(NAMING_SYSTEM, user, schema, tag="names-v1")
    valid = {c["id"] for c in groups}
    return {c["id"]: {"name": _no_dashes(c["name"]), "description": _no_dashes(c["description"]), "model": model}
            for c in raw.get("clusters", []) if c.get("id") in valid}
