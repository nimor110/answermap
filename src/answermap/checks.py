"""Deterministic checks.

Every check returns a CheckResult with a score on the 0-2 scale and the
evidence behind it. Criteria marked `llm` are returned as pending; criteria
needing data that is not connected yet (Search Console, SERP) are returned as
missing_data. Nothing here calls an external service.
"""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field
from typing import Callable
from urllib.parse import urlparse

from .models import Article, Block
from .principles import Criterion, Principles

# status values
SCORED = "scored"              # final, from code
PROVISIONAL = "provisional"    # code score, LLM will refine (code+llm)
PENDING_LLM = "pending_llm"    # needs the LLM (phase 2)
MISSING_DATA = "missing_data"  # needs gsc / serp data
NOT_APPLICABLE = "not_applicable"


@dataclass
class CheckResult:
    criterion: str
    status: str
    score: int | None = None
    evidence: list[str] = field(default_factory=list)
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Context:
    """Information about the whole article set, needed by some checks."""
    corpus_urls: set[str] = field(default_factory=set)
    available_data: set[str] = field(default_factory=set)   # e.g. {"gsc", "serp"}
    own_domains: set[str] = field(default_factory=set)      # brand and related sites: not external sources
    competitor_domains: dict[str, str] = field(default_factory=dict)   # domain -> competitor name


def domain_of(url: str) -> str:
    return urlparse(url).netloc.lower().split(":")[0].removeprefix("www.")


def _matches(domain: str, domains) -> str | None:
    for d in domains:
        if domain == d or domain.endswith("." + d):
            return d
    return None


def norm_url(url: str | None) -> str:
    if not url:
        return ""
    p = urlparse(url)
    return (p.netloc.lower().removeprefix("www.") + p.path.rstrip("/")).lower()


def _first_words(text: str, n: int = 12) -> str:
    words = text.split()
    return " ".join(words[:n]) + (" ..." if len(words) > n else "")


def _compile(patterns: list[str]) -> re.Pattern:
    return re.compile(r"^\s*(?:" + "|".join(patterns) + r")\b", re.I)


# ---------------------------------------------------------------------------
# individual checks: (article, criterion, context) -> (score, evidence, details)
# ---------------------------------------------------------------------------

def check_key_takeaways(a: Article, c: Criterion, ctx: Context):
    label = _compile(c.params.get("patterns", ["key takeaways"]))
    blocks = a.blocks
    top_n = max(6, math.ceil(len(blocks) * c.params.get("top_share", 0.25)))
    for i, b in enumerate(blocks):
        if b.kind in ("heading", "paragraph") and label.search(b.text):
            near_top = i < top_n
            following = blocks[i + 1:i + 3]
            has_list = any(x.kind == "list" for x in following) or (b.kind == "paragraph" and len(b.text.split()) > 25)
            where = "near the top" if near_top else f"late in the article (block {i + 1} of {len(blocks)})"
            ev = [f"Summary label found {where}: \"{_first_words(b.text)}\""]
            if near_top and has_list:
                return 2, ev, {"position": i}
            if not has_list:
                ev.append("Not followed by a list")
            return 1, ev, {"position": i}
    # unlabelled list right after the intro, before the first H2
    for i, b in enumerate(blocks[:top_n]):
        if b.kind == "heading" and b.level == 2:
            break
        if b.kind == "list" and i > 0:
            return 1, ["Unlabelled list before the first H2 (possible summary)"], {"position": i}
    return 0, ["No summary or key takeaways near the top"], {}


def _is_question(text: str, words: set[str]) -> bool:
    t = re.sub(r"^\s*(\d+[.)]|step \d+:?)\s*", "", text.strip(), flags=re.I)
    if t.endswith("?") or "?" in t:
        return True
    first = re.split(r"[\s:,]", t.lower(), maxsplit=1)[0] if t else ""
    return first in words


def check_question_headings(a: Article, c: Criterion, ctx: Context):
    words = set(c.params.get("question_words", []))
    th = c.params.get("thresholds", {"two": 0.5, "one": 0.2})
    h2 = [b for b in a.headings if b.level == 2]
    if not h2:
        return 0, ["No H2 headings"], {"h2": 0}
    questions = [b.text for b in h2 if _is_question(b.text, words)]
    share = len(questions) / len(h2)
    score = 2 if share >= th["two"] else 1 if share >= th["one"] else 0
    ev = [f"{len(questions)} of {len(h2)} H2s are questions ({share:.0%})"]
    others = [b.text for b in h2 if b.text not in questions][:3]
    if others and score < 2:
        ev.append("Not phrased as questions: " + "; ".join(f'"{t}"' for t in others))
    return score, ev, {"h2": len(h2), "questions": len(questions), "share": round(share, 2)}


def find_faq(a: Article, c: Criterion) -> list[dict]:
    """Return FAQ pairs [{q, a, words}] found in the page body."""
    label = re.compile("|".join(c.params.get("heading_patterns", ["faq"])), re.I)
    blocks = a.blocks
    start = next((i for i, b in enumerate(blocks) if b.kind == "heading" and label.search(b.text)), None)
    if start is None:
        return []
    level = blocks[start].level
    pairs: list[dict] = []
    current: dict | None = None
    for b in blocks[start + 1:]:
        if b.kind == "heading" and b.level <= level:
            break
        is_q = (b.kind == "heading") or (b.kind == "paragraph" and b.text.endswith("?") and len(b.text.split()) <= 25)
        if is_q:
            if current:
                pairs.append(current)
            current = {"q": b.text, "a": ""}
        elif current is not None:
            text = b.text if b.kind != "list" else " ".join(b.items)
            current["a"] = (current["a"] + " " + text).strip()
    if current:
        pairs.append(current)
    for p in pairs:
        p["words"] = len(p["a"].split())
    return [p for p in pairs if p["a"]]


def check_faq_section(a: Article, c: Criterion, ctx: Context):
    pairs = find_faq(a, c)
    source = "page body"
    if not pairs and a.schema_faq:
        pairs = [{"q": f["q"], "a": f["a"], "words": len(f["a"].split())} for f in a.schema_faq]
        source = "FAQPage schema only"
    if not pairs:
        return 0, ["No FAQ section found"], {"questions": 0}
    min_q = c.params.get("min_questions", 3)
    max_w = c.params.get("max_answer_words", 80)
    lengths = sorted(p["words"] for p in pairs)
    median = lengths[len(lengths) // 2]
    long_answers = [p["q"] for p in pairs if p["words"] > max_w]
    ev = [f"{len(pairs)} questions found ({source}), median answer {median} words"]
    if long_answers:
        ev.append(f"Answers over {max_w} words: " + "; ".join(f'"{q}"' for q in long_answers[:3]))
    score = 2 if len(pairs) >= min_q and median <= max_w else 1
    if len(pairs) < min_q:
        ev.append(f"Fewer than {min_q} questions")
    return score, ev, {"questions": len(pairs), "median_words": median, "source": source}


def check_structured_data(a: Article, c: Criterion, ctx: Context):
    art_types = set(c.params.get("article_types", ["Article", "BlogPosting"]))
    found = sorted(art_types & set(a.schema_types))
    has_faq_schema = "FAQPage" in a.schema_types
    faq_cfg = Criterion(id="faq", name="", method="code", scale={}, weights={}, evidence_level="hypothesis",
                        params={"heading_patterns": ["faq", "frequently asked", "common questions"]})
    has_faq_body = bool(find_faq(a, faq_cfg))
    ev = [f"Schema types: {', '.join(a.schema_types) or 'none'}"]
    if not found:
        return 0, ev + ["No Article / BlogPosting schema"], {"faq_schema": has_faq_schema}
    if has_faq_body and not has_faq_schema:
        return 1, ev + ["Page has an FAQ section but no FAQPage schema"], {"faq_schema": False}
    return 2, ev, {"faq_schema": has_faq_schema}


STAT = re.compile(
    r"\d+(?:[.,]\d+)?\s?%|\b\d+(?:[.,]\d+)?\s?(?:x|times)\b|[$€£]\s?\d|"
    r"\b\d+(?:[.,]\d+)?\s?(?:million|billion|bn|thousand)\b|\b\d+ (?:out of|in) \d+\b|"
    r"\b\d+(?:[.,]\d+)? percent\b", re.I)
SENTENCE = re.compile(r"(?<=[.!?])\s+")


def check_sourced_statistics(a: Article, c: Criterion, ctx: Context):
    placeholders = [re.compile(p, re.I) for p in c.params.get("placeholder_patterns", [])]
    attribution = re.compile("|".join(re.escape(p) for p in c.params.get("attribution_patterns", [])), re.I)
    text = a.text
    found_ph = sorted({m.group(0) for p in placeholders for m in p.finditer(text)})
    if found_ph:
        return 0, ["Placeholders found: " + ", ".join(found_ph[:5])], {"placeholders": found_ph}
    stats, sourced, unsourced_examples = 0, 0, []
    for b in a.blocks:
        if b.kind not in ("paragraph", "list"):
            continue
        chunks = b.items if b.kind == "list" else SENTENCE.split(b.text)
        for s in chunks:
            if not STAT.search(s):
                continue
            stats += 1
            if b.links or attribution.search(s):
                sourced += 1
            elif len(unsourced_examples) < 3:
                unsourced_examples.append(_first_words(s, 16))
    if stats == 0:   # an article without figures is not penalised: the criterion does not apply
        return None, ["No statistics in the article (percentages, multipliers, amounts): not applicable"], {"stats": 0}
    share = sourced / stats
    ev = [f"{stats} statistics found, {sourced} linked or attributed ({share:.0%})"]
    if unsourced_examples:
        ev.append("Without source: " + "; ".join(f'"{e}"' for e in unsourced_examples))
    score = 2 if share >= c.params.get("sourced_share", 0.5) else 1
    return score, ev, {"stats": stats, "sourced": sourced}


COMPARISON = re.compile(r"\bvs\.?\b|\bversus\b|\bcompar|\bdifference", re.I)


def check_comparison_tables(a: Article, c: Criterion, ctx: Context):
    tables = [b for b in a.blocks if b.kind == "table"]
    if tables:
        dims = ", ".join(f"{len(t.rows)}x{max(len(r) for r in t.rows)}" for t in tables)
        return 2, [f"{len(tables)} table(s) found ({dims})"], {"tables": len(tables)}
    comp = [b.text for b in a.headings if COMPARISON.search(b.text)]
    if comp or COMPARISON.search(a.title):
        return 1, [f"Comparison content without a table: \"{(comp or [a.title])[0]}\""], {"tables": 0}
    return 0, ["No table and no comparison section"], {"tables": 0}


def check_internal_links(a: Article, c: Criterion, ctx: Context):
    own = norm_url(a.url)
    targets = sorted({norm_url(l.href) for l in a.links} & ctx.corpus_urls - {own})
    n = len(targets)
    two, one = c.params.get("two", 3), c.params.get("one", 1)
    score = 2 if n >= two else 1 if n >= one else 0
    ev = [f"Links to {n} other article(s) in the set"]
    if targets:
        ev.append("Linked: " + ", ".join(t.rsplit("/", 1)[-1] for t in targets[:6]))
    other_internal = len({norm_url(l.href) for l in a.links if l.internal} - ctx.corpus_urls - {own})
    if other_internal:
        ev.append(f"{other_internal} other internal link(s) to non-article pages (products, contact, ...)")
    return score, ev, {"article_links": n, "targets": targets}


def check_external_sources(a: Article, c: Criterion, ctx: Context):
    """Links that leave the brand's sites, not counting social networks, shares and competitors."""
    raw = c.params.get("ignore_domains", [])
    exact = {d[1:] for d in raw if d.startswith("=")}          # "=google.com": that domain only
    ignore = {d for d in raw if not d.startswith("=")}
    own = set(ctx.own_domains) | ({domain_of(a.url)} if a.url else set())
    sources, competitors = {}, {}
    for l in a.links:
        if l.internal or not l.href.startswith(("http://", "https://")):
            continue
        d = domain_of(l.href)
        if not d or d in exact or _matches(d, own) or _matches(d, ignore):
            continue
        comp = _matches(d, ctx.competitor_domains)
        if comp:
            competitors[ctx.competitor_domains[comp]] = d
            continue
        sources.setdefault(d, l.text or l.href)
    n = len(sources)
    two, one = c.params.get("two", 3), c.params.get("one", 1)
    score = 2 if n >= two else 1 if n >= one else 0
    ev = [f"Links to {n} external source(s)" + (": " + ", ".join(sorted(sources)[:6]) if sources else "")]
    if competitors:
        ev.append("Links to competitors (not counted): " + ", ".join(sorted(competitors)))
    return score, ev, {"external_domains": sorted(sources), "competitor_links": sorted(competitors)}


def check_scannable_structure(a: Article, c: Criterion, ctx: Context):
    paras = [b for b in a.blocks if b.kind == "paragraph"]
    avg = sum(p.word_count for p in paras) / len(paras) if paras else 0
    lists = sum(1 for b in a.blocks if b.kind in ("list", "table"))
    short = avg <= c.params.get("max_avg_paragraph_words", 70)
    score = 2 if short and lists else 1 if short or lists else 0
    ev = [f"Average paragraph {avg:.0f} words, {lists} list(s)/table(s)"]
    return score, ev, {"avg_paragraph_words": round(avg), "lists_tables": lists}


CHECKS: dict[str, Callable] = {
    "key_takeaways": check_key_takeaways,
    "question_headings": check_question_headings,
    "faq_section": check_faq_section,
    "structured_data": check_structured_data,
    "sourced_statistics": check_sourced_statistics,
    "comparison_tables": check_comparison_tables,
    "internal_links": check_internal_links,
    "external_sources": check_external_sources,
    "scannable_structure": check_scannable_structure,
}


# ---------------------------------------------------------------------------

def apply_judgment(results: list[CheckResult], judgment: dict | None) -> list[CheckResult]:
    """Overlay LLM scores: final for llm criteria, refinement for code+llm ones."""
    if not judgment:
        return results
    out = []
    for r in results:
        j = judgment.get("criteria", {}).get(r.criterion)
        if j is None or r.status in (NOT_APPLICABLE, MISSING_DATA):
            out.append(r)
            continue
        llm_ev = f"AI ({judgment.get('model')}): {j['reason']}"
        if j["evidence"] and j["evidence"].lower() != "none found":
            llm_ev += f" Quote: \"{j['evidence']}\"" + ("" if j["quote_verified"] else " [quote not found in the article]")
        details = dict(r.details)
        details.update({"llm_score": j["score"], "code_score": r.score, "quote_verified": j["quote_verified"],
                        "model": judgment.get("model")})
        evidence = ([llm_ev] + r.evidence) if r.status == PENDING_LLM else (r.evidence + [llm_ev])
        evidence = [e for e in evidence if e != "Scored by the LLM in phase 2"]
        out.append(CheckResult(r.criterion, SCORED, j["score"], evidence, details))
    return out


def run_checks(a: Article, principles: Principles, ctx: Context) -> list[CheckResult]:
    results = []
    for c in principles.criteria:
        if c.applies_to and a.source not in c.applies_to:
            results.append(CheckResult(c.id, NOT_APPLICABLE, evidence=[f"Only for: {', '.join(c.applies_to)}"]))
            continue
        missing = [n for n in c.needs if n not in ctx.available_data]
        if missing:
            results.append(CheckResult(c.id, MISSING_DATA, evidence=[f"Needs: {', '.join(missing)}"]))
            continue
        fn = CHECKS.get(c.id)
        if c.method == "llm" or fn is None:
            results.append(CheckResult(c.id, PENDING_LLM, evidence=["Scored by the LLM in phase 2"]))
            continue
        score, evidence, details = fn(a, c, ctx)
        if score is None:      # the check found nothing the criterion is about
            results.append(CheckResult(c.id, NOT_APPLICABLE, None, evidence, details))
            continue
        status = PROVISIONAL if c.method == "code+llm" else SCORED
        results.append(CheckResult(c.id, status, score, evidence, details))
    return results


def summarize(a: Article, results: list[CheckResult], principles: Principles, top_n: int = 3) -> dict:
    """Weighted total over the criteria scored so far, plus the top fixes."""
    smax = principles.scale_max
    got = total = 0.0
    gaps = []
    for r in results:
        if r.score is None:
            continue
        c = principles.get(r.criterion)
        w = c.weight_for(a.tags)
        if w <= 0:          # criterion switched off for this analysis
            continue
        got += r.score * w
        total += smax * w
        if r.score < smax:
            gaps.append(((smax - r.score) * w, c, r))
    gaps.sort(key=lambda g: -g[0])
    return {
        "score_pct": round(100 * got / total) if total else None,
        "criteria_scored": sum(1 for r in results if r.score is not None),
        "criteria_total": len(results),
        "top_fixes": [{"criterion": c.id, "name": c.name, "score": r.score, "fix": c.fix,
                       "why": r.evidence[0] if r.evidence else ""} for _, c, r in gaps[:top_n]],
    }
