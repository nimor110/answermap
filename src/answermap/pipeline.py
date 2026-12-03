"""Orchestration: ingest from a connector, run checks, export results."""

from __future__ import annotations

import copy
import csv
import json
from pathlib import Path

from .checks import Context, apply_judgment, norm_url, run_checks, summarize
from .connectors.base import Connector
from .principles import Principles
from .storage import Store


def ingest(store: Store, connector: Connector, *, lang: str | None = None,
           keep_news: bool = False, label: str | None = None, log=print) -> int:
    run_id = store.new_run(connector.describe() | {"lang_filter": lang, "keep_news": keep_news}, label)
    n_in = n_out = 0
    for a in connector.articles():
        reason = None
        if lang and a.lang and a.lang != lang:
            reason = f"language is '{a.lang}', not '{lang}'"
        elif not keep_news and a.content_type == "news":
            reason = f"looks like news/event: {a.content_type_reason}"
        elif not keep_news and a.content_type == "short":
            reason = f"too short to score: {a.content_type_reason}"
        elif a.word_count < 50:
            reason = "almost no text extracted"
        store.add_article(run_id, a, included=reason is None, reason=reason)
        if reason:
            n_out += 1
        else:
            n_in += 1
        log(f"  {'+' if not reason else '-'} {a.title[:70]}" + (f"  ({reason})" if reason else ""))
    store.commit()
    for line in getattr(connector, "log", []):
        log("  ! " + line)
    log(f"Run {run_id}: {n_in} articles included, {n_out} excluded")
    return run_id


def brand_domains(store: Store, run_id: int, brand_path: str | Path = "brand.yaml") -> tuple[set[str], dict[str, str]]:
    """(own domains, competitor domain -> name) from brand.yaml, when it describes this run's brand."""
    path = Path(brand_path)
    if not path.exists():
        return set(), {}
    from .aiaudit import load_brand
    b = load_brand(path)
    wanted = (store.audits(run_id).get("settings") or {}).get("brand")
    if wanted and wanted.lower() != b.name.lower():
        return set(), {}
    return set(b.domains + b.related_domains), {d: c.name for c in b.competitors for d in c.domains}


def custom_weights(store: Store, run_id: int) -> dict[str, float]:
    """Weights chosen by the user for this analysis (advanced mode); 0 switches a criterion off."""
    return {k: float(v) for k, v in ((store.audits(run_id).get("settings") or {}).get("weights") or {}).items()}


def apply_weights(principles: Principles, weights: dict[str, float]) -> Principles:
    """A copy of the principles where each listed criterion has one weight for every article."""
    if not weights:
        return principles
    p = copy.deepcopy(principles)
    for c in p.criteria:
        if c.id in weights:
            c.weights = {"default": weights[c.id]}
    return p


def check(store: Store, run_id: int, principles: Principles, available_data: set[str] | None = None,
          brand_path: str | Path = "brand.yaml") -> None:
    principles = apply_weights(principles, custom_weights(store, run_id))
    articles = store.articles(run_id)
    own, competitors = brand_domains(store, run_id, brand_path)
    judgments = store.judgments(run_id)
    coverage = {}
    for kind, audit in store.audits(run_id).items():
        if kind.startswith("topic:"):
            coverage.update({aid: c for aid, c in audit.get("coverage", {}).items() if c.get("score") is not None})
    corpus = {norm_url(a.url) for a in articles if a.url}
    for a in articles:
        j = dict(judgments.get(a.id) or {})
        if j:
            for key in ("stage", "intent"):
                if j.get(key):
                    a.tags.setdefault(key, j[key])
        data = set(available_data or set())
        if a.id in coverage:   # AI Overview coverage from the phase 3 audit
            c = coverage[a.id]
            missing = [s["subtopic"] for s in c["subtopics"] if s["status"] != "covered"]
            j.setdefault("model", c.get("model"))
            j["criteria"] = {**j.get("criteria", {}), "ai_overview_coverage": {
                "score": c["score"], "evidence": "none found", "quote_verified": True,
                "reason": f"Covers {round(100 * c['share'])}% of the subtopics in the AI Overview answers."
                          + (f" Not or only partly covered: {', '.join(missing)}." if missing else "")}}
            data.add("serp")
        ctx = Context(corpus_urls=corpus, available_data=data, own_domains=own, competitor_domains=competitors)
        results = apply_judgment(run_checks(a, principles, ctx), j or None)
        store.save_checks(run_id, a.id, results, summarize(a, results, principles))
    store.commit()


def judge(store: Store, run_id: int, principles: Principles, provider, *, limit: int | None = None,
          article_ids: list[str] | None = None, log=print) -> int:
    from .judge import judge_article

    articles = store.articles(run_id)
    done = store.judgments(run_id)
    todo = [a for a in articles if (article_ids is None or a.id in article_ids) and a.id not in done]
    if limit:
        todo = todo[:limit]
    ctx = Context(corpus_urls={norm_url(a.url) for a in articles if a.url})
    for k, a in enumerate(todo, 1):
        code = {r.criterion: r for r in run_checks(a, principles, ctx)}
        try:
            result = judge_article(provider, a, principles, code)
        except Exception as e:  # keep going: one failure should not stop the run
            log(f"  [{k}/{len(todo)}] FAILED {a.title[:60]}: {e}")
            continue
        store.save_judgment(run_id, a.id, result)
        unverified = sum(1 for c in result["criteria"].values() if not c["quote_verified"])
        log(f"  [{k}/{len(todo)}] {a.title[:60]}  ({result['model']}, {result['stage']}, {result['intent']}"
            + (f", {unverified} unverified quote(s)" if unverified else "") + ")")
    return len(todo)


def judge_all_titles(store: Store, run_id: int, principles: Principles, provider) -> int:
    """Score every title in one call and store it in each article's judgment."""
    from .judge import judge_titles

    articles = store.articles(run_id)
    judgments = store.judgments(run_id)
    for start in range(0, len(articles), 80):
        chunk = articles[start:start + 80]
        for aid, res in judge_titles(provider, chunk, principles, judgments).items():
            j = judgments.get(aid) or {"criteria": {}, "model": res["model"]}
            j.setdefault("criteria", {})["title_clarity"] = {k: v for k, v in res.items() if k != "model"}
            store.save_judgment(run_id, aid, j)
    return len(articles)


def name_map_clusters(store: Store, run_id: int, provider) -> int:
    from .judge import name_clusters

    data = store.get_map(run_id)
    if not data:
        return 0
    names = name_clusters(provider, data)
    for c in data["clusters"]:
        if c["id"] in names:
            c["name"] = names[c["id"]]["name"]
            c["description"] = names[c["id"]]["description"]
    store.save_map(run_id, data)
    return len(names)


SOURCE_LABELS = ("Official", "Media")


def source_suggestions(store: Store, run_id: int, per_article: int = 5) -> dict[str, list[dict]]:
    """External sources to cite, per article: pages that Google's AI answers already cite for the
    article's own searches. Only official bodies and media; never competitors, the brand or other vendors.
    These are real URLs from the search results, not generated by a model."""
    from .checks import domain_of
    articles = {a.id: a for a in store.articles(run_id)}
    linked = {aid: {domain_of(l.href) for l in a.links if not l.internal} for aid, a in articles.items()}
    out: dict[str, list[dict]] = {}
    for kind, audit in store.audits(run_id).items():
        if not kind.startswith("topic:"):
            continue
        for r in audit.get("results", []):
            for ref in r.get("references") or []:
                if ref.get("label") not in SOURCE_LABELS or ref.get("competitor") or not ref.get("link"):
                    continue
                d = ref.get("domain") or domain_of(ref["link"])
                for aid in r.get("articles", []):
                    items = out.setdefault(aid, [])
                    if d in linked.get(aid, set()) or any(x["domain"] == d for x in items):
                        continue
                    items.append({"title": ref.get("title") or d, "link": ref["link"], "domain": d,
                                  "label": ref["label"], "source": ref.get("source") or d, "query": r["query"]})
    return {aid: items[:per_article] for aid, items in out.items() if items}


def pair_texts(store: Store, run_id: int, cmap: dict | None) -> dict[str, list[list[str]]]:
    """Full text, block by block, of the articles that appear in a copied or competing pair,
    so the interface can show both articles side by side. Each block is [kind, text]."""
    if not cmap:
        return {}
    wanted = {x for p in cmap.get("copied", []) + cmap.get("cannibalization", []) for x in (p["a"], p["b"])}
    out = {}
    for a in store.articles(run_id):
        if a.id not in wanted:
            continue
        blocks = []
        for b in a.blocks:
            if b.kind == "heading":
                blocks.append(["h", b.text])
            elif b.kind == "paragraph" and b.text.strip():
                blocks.append(["p", b.text])
            elif b.kind == "list":
                blocks.append(["l", "\n".join(b.items)])
            elif b.kind == "table":
                blocks.append(["t", f"[table, {len(b.rows)} rows]"])
        out[a.id] = blocks
    return out


def run_bundle(store: Store, run_id: int, principles: Principles) -> dict:
    """Everything the interface needs about one run, in one JSON object."""
    run = next((r for r in store.runs() if r["id"] == run_id), None)
    custom = custom_weights(store, run_id)
    checks = store.checks(run_id)
    summaries = store.summaries(run_id)
    judgments = store.judgments(run_id)
    cmap = store.get_map(run_id)
    node = {n["id"]: n for n in (cmap or {}).get("nodes", [])}
    articles = []
    for r in store.article_rows(run_id):
        aid = r["article_id"]
        articles.append({
            "id": aid, "title": r["title"], "url": r["url"], "words": r["word_count"],
            "lastmod": r["lastmod"], "published": json.loads(r["data"]).get("published"),
            "lang": r["lang"], "content_type": r["content_type"],
            "included": bool(r["included"]), "exclude_reason": r["exclude_reason"],
            "summary": summaries.get(aid), "checks": checks.get(aid), "judgment": judgments.get(aid),
            "cluster": node.get(aid, {}).get("cluster"), "role": node.get(aid, {}).get("role"),
            "inlinks": node.get(aid, {}).get("inlinks"), "outlinks": node.get(aid, {}).get("outlinks"),
        })
    return {
        "run": {"id": run_id, "created_at": run["created_at"] if run else None,
                "label": run["label"] if run else None,
                "source": json.loads(run["source"]) if run else {}},
        "criteria": [{"id": c.id, "name": c.name, "method": c.method, "description": c.description,
                      "scale": c.scale, "weights": c.weights, "evidence_level": c.evidence_level,
                      "source": c.source, "fix": c.fix, "needs": c.needs,
                      "default_weight": float(c.weights.get("default", 1.0)),
                      "weight": custom.get(c.id, float(c.weights.get("default", 1.0)))} for c in principles.criteria],
        "articles": articles,
        "map": cmap,
        "audits": store.audits(run_id),
        "sources": source_suggestions(store, run_id),
        "texts": pair_texts(store, run_id, cmap),
    }


def build_content_map(store: Store, run_id: int, principles: Principles, db_path: str) -> dict:
    from .contentmap import MapSettings, boilerplate, build_map, compare_pair, copied_pairs
    from .embed import DEFAULT_MODEL, Embedder

    articles = store.articles(run_id)
    judgments = store.judgments(run_id)
    cfg = principles.map_settings
    embedder = Embedder(db_path, model_name=cfg.get("embedding_model", DEFAULT_MODEL))
    V = embedder.articles(articles)
    scope = {aid: j.get("scope") for aid, j in judgments.items() if j.get("scope")}
    data = build_map(articles, V @ V.T, MapSettings.from_dict(cfg), scope=scope)

    # explain each too-similar pair (matching headings and paragraphs)
    by_id = {a.id: a for a in articles}
    common = boilerplate(articles)
    for pair in data["cannibalization"]:
        pair["details"] = compare_pair(by_id[pair["a"]], by_id[pair["b"]], embedder.encode, judgments, common)
    # copied passages anywhere in the blog (also between articles that are not similar overall)
    data["copied"] = copied_pairs(articles, common)
    data["boilerplate_passages"] = len(common)

    # keep AI-given topic names when a topic has exactly the same articles as before
    old = store.get_map(run_id)
    if old:
        named = {frozenset(c["members"]): c for c in old["clusters"] if c.get("name")}
        for c in data["clusters"]:
            prev = named.get(frozenset(c["members"]))
            if prev:
                c["name"], c["description"] = prev["name"], prev.get("description", "")
    store.save_map(run_id, data)
    return data


def export_map(store: Store, run_id: int, out_dir: Path) -> list[Path]:
    from .report import render_map_html

    data = store.get_map(run_id)
    if not data:
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    titles = {n["id"]: n["title"] for n in data["nodes"]}
    files = []

    p = out_dir / "map.json"
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    files.append(p)

    p = out_dir / "clusters.csv"
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["cluster", "name", "keywords", "description", "size", "cohesion", "pillar_candidate",
                    "missing_pillar", "note", "members"])
        for c in data["clusters"]:
            w.writerow([c["id"], c.get("name", ""), c["label"], c.get("description", ""), c["size"],
                        c["cohesion"], titles.get(c["pillar"], ""),
                        "yes" if c["missing_pillar"] else "", c["missing_pillar_reason"],
                        " | ".join(titles[m] for m in c["members"])])
    files.append(p)

    p = out_dir / "link_suggestions.csv"
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["from_article", "to_article", "to_url", "type", "similarity", "anchor_hint"])
        for s in data["suggestions"]:
            w.writerow([s["source_title"], s["target_title"], s["target_url"], s["type"], s["similarity"], s["anchor_hint"]])
    files.append(p)

    p = out_dir / "cannibalization.csv"
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["article_a", "article_b", "similarity", "title_overlap", "same_cluster"])
        for c in data["cannibalization"]:
            w.writerow([c["a_title"], c["b_title"], c["similarity"], c["title_overlap"], c["same_cluster"]])
    files.append(p)

    p = out_dir / "map.html"
    p.write_text(render_map_html(data, store.summaries(run_id)), encoding="utf-8")
    files.append(p)
    return files


def export(store: Store, run_id: int, principles: Principles, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = store.article_rows(run_id)
    checks = store.checks(run_id)
    summaries = store.summaries(run_id)
    judgments = store.judgments(run_id)
    crit_ids = [c.id for c in principles.criteria]

    table = out_dir / "articles.csv"
    with table.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["title", "url", "words", "lastmod", "topic", "stage", "intent", "score_pct",
                    "criteria_scored", *crit_ids, "fix_1", "fix_2", "fix_3"])
        for r in rows:
            if not r["included"]:
                continue
            s = summaries.get(r["article_id"], {})
            c = checks.get(r["article_id"], {})
            j = judgments.get(r["article_id"], {})
            cells = []
            for cid in crit_ids:
                res = c.get(cid, {})
                cells.append("" if res.get("score") is None else res["score"])
            fixes = [f"{x['name']}: {x['fix']}" for x in s.get("top_fixes", [])]
            w.writerow([r["title"], r["url"], r["word_count"], r["lastmod"], j.get("topic", ""),
                        j.get("stage", ""), j.get("intent", ""), s.get("score_pct"),
                        f"{s.get('criteria_scored')}/{s.get('criteria_total')}", *cells,
                        *(fixes + ["", "", ""])[:3]])

    excluded = out_dir / "excluded.csv"
    with excluded.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["title", "url", "lang", "content_type", "reason"])
        for r in rows:
            if not r["included"]:
                w.writerow([r["title"], r["url"], r["lang"], r["content_type"], r["exclude_reason"]])

    full = out_dir / "results.json"
    payload = {
        "run_id": run_id,
        "criteria": [{"id": c.id, "name": c.name, "method": c.method, "scale": c.scale,
                      "evidence_level": c.evidence_level, "source": c.source} for c in principles.criteria],
        "articles": [{
            "id": r["article_id"], "title": r["title"], "url": r["url"], "lang": r["lang"],
            "content_type": r["content_type"], "words": r["word_count"], "lastmod": r["lastmod"],
            "included": bool(r["included"]), "exclude_reason": r["exclude_reason"],
            "summary": summaries.get(r["article_id"]), "checks": checks.get(r["article_id"]),
            "judgment": judgments.get(r["article_id"]),
        } for r in rows],
    }
    full.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return [table, excluded, full]
