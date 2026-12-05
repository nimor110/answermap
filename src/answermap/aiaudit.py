"""AI visibility audit (phase 3).

For one topic of the blog:
1. target queries per article (from Search Console later; for now proposed by the LLM),
   plus an alternative phrasing to test stability;
2. Google results and AI Overview for each query (SERP API, cached, with a budget);
3. every cited source labelled (Brand, Competitor, Official, Commercial, Media, Creator, UGC);
4. competitors cited as sources, and brands named inside the AI answer text;
5. share of voice, stability between phrasings, and coverage: which subtopics of the
   AI answer the article does not cover.

Brand check: searches the brand name alone and with qualifier words, finds what else
the name means in search ("visibility competitors") and which words remove them.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .judge import _no_dashes, render
from .llm import Provider
from .serp import BudgetExceeded, SerpError, domain_of, is_google

LABELS = ["Brand", "Competitor", "Official", "Commercial", "Media", "Creator", "UGC"]

UGC_DOMAINS = {"reddit.com", "quora.com", "stackexchange.com", "stackoverflow.com", "facebook.com", "x.com",
               "twitter.com", "tiktok.com", "instagram.com", "linkedin.com", "pinterest.com"}
CREATOR_DOMAINS = {"youtube.com", "m.youtube.com", "medium.com", "substack.com", "vimeo.com"}
MEDIA_DOMAINS = {"wikipedia.org", "en.wikipedia.org", "forbes.com", "techcrunch.com", "therobotreport.com",
                 "mmh.com", "automationworld.com", "machinedesign.com", "supplychaindive.com", "logisticsmgmt.com"}
OFFICIAL_SUFFIX = (".gov", ".gov.uk", ".mil", ".edu", ".europa.eu", ".int")
OFFICIAL_DOMAINS = {"iso.org", "osha.gov", "nist.gov", "ansi.org", "europa.eu", "who.int", "ifr.org", "a3automate.org"}


@dataclass
class Competitor:
    name: str
    domains: list[str] = field(default_factory=list)
    products: list[str] = field(default_factory=list)


@dataclass
class BrandProfile:
    name: str
    full_name: str = ""
    domains: list[str] = field(default_factory=list)
    related_domains: list[str] = field(default_factory=list)
    products: list[str] = field(default_factory=list)
    gl: str = "us"
    hl: str = "en"
    competitors: list[Competitor] = field(default_factory=list)
    ambiguity_names: list[str] = field(default_factory=list)
    qualifiers: list[str] = field(default_factory=list)

    def owns(self, domain: str) -> bool:
        return any(domain == d or domain.endswith("." + d) for d in self.domains + self.related_domains)

    def competitor_for(self, domain: str) -> Competitor | None:
        for c in self.competitors:
            if any(domain == d or domain.endswith("." + d) for d in c.domains):
                return c
        return None


def load_brand(path: str | Path = "brand.yaml") -> BrandProfile:
    d = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    b, m, amb = d.get("brand", {}), d.get("market", {}), d.get("ambiguity", {}) or {}
    return BrandProfile(
        name=b.get("name", ""), full_name=b.get("full_name", ""), domains=b.get("domains", []),
        related_domains=b.get("related_domains", []), products=[str(p) for p in b.get("products", [])],
        gl=m.get("gl", "us"), hl=m.get("hl", "en"),
        competitors=[Competitor(c["name"], c.get("domains", []), [str(p) for p in c.get("products", [])])
                     for c in d.get("competitors", [])],
        ambiguity_names=amb.get("names") or [b.get("name", "")],
        qualifiers=amb.get("qualifiers") or [])


# ---------------------------------------------------------------------------
# source labels

def competitor_by_name(brand: BrandProfile, company: str, domain: str) -> str | None:
    """Competitors entered by name only (no domains): match the company name the labeller found,
    or the name inside the domain (for example "semrush" in semrush.com)."""
    company, host = company.lower(), domain.lower().split(".")
    for c in brand.competitors:
        n = c.name.lower()
        key = re.sub(r"[^a-z0-9]", "", n)
        if company and (company == n or company.startswith(n + " ") or n.startswith(company + " ")):
            return c.name
        if len(key) >= 4 and any(re.sub(r"[^a-z0-9]", "", part) == key for part in host):
            return c.name
    return None


def rule_label(domain: str, brand: BrandProfile) -> tuple[str | None, str | None]:
    if brand.owns(domain):
        return "Brand", None
    comp = brand.competitor_for(domain)
    if comp:
        return "Competitor", comp.name
    base = ".".join(domain.split(".")[-2:])
    if domain in UGC_DOMAINS or base in UGC_DOMAINS or "forum" in domain:
        return "UGC", None
    if domain in CREATOR_DOMAINS or base in CREATOR_DOMAINS:
        return "Creator", None
    if domain in OFFICIAL_DOMAINS or base in OFFICIAL_DOMAINS or domain.endswith(OFFICIAL_SUFFIX):
        return "Official", None
    if domain in MEDIA_DOMAINS or base in MEDIA_DOMAINS:
        return "Media", None
    return None, None


LABEL_SYSTEM = """You classify websites that appear in Google results about a B2B topic.
For each domain choose one type:
- Official: public bodies, standards organisations, universities, industry associations
- Commercial: companies selling products or services (vendors, distributors, integrators, marketplaces)
- Media: news sites, trade press, magazines, encyclopedias
- Creator: independent experts, personal blogs, video creators
- UGC: forums, Q&A sites, social posts
Also say whether the company sells products similar to the brand described (a possible competitor).
Write in English. Do not use em dashes."""


def label_domains(provider: Provider, items: list[dict], brand: BrandProfile, store_db) -> dict[str, dict]:
    """Labels for unknown domains, cached in SQLite (domain_labels)."""
    store_db.execute("CREATE TABLE IF NOT EXISTS domain_labels (domain TEXT PRIMARY KEY, label TEXT, "
                     "similar INTEGER, company TEXT)")
    out = {}
    todo = []
    for it in items:
        row = store_db.execute("SELECT label, similar, company FROM domain_labels WHERE domain = ?",
                               (it["domain"],)).fetchone()
        if row:
            out[it["domain"]] = {"label": row[0], "similar": bool(row[1]), "company": row[2]}
        else:
            todo.append(it)
    for start in range(0, len(todo), 40):
        chunk = todo[start:start + 40]
        user = (f"BRAND: {brand.full_name or brand.name}, products: {', '.join(brand.products)}\n\nDOMAINS:\n" +
                "\n".join(f"- {i['domain']} | {i['title'][:90]} | {i.get('snippet', '')[:140]}" for i in chunk))
        schema = {"type": "object", "properties": {"domains": {"type": "array", "items": {"type": "object", "properties": {
            "domain": {"type": "string"},
            "type": {"type": "string", "enum": ["Official", "Commercial", "Media", "Creator", "UGC"]},
            "sells_similar_products": {"type": "boolean"},
            "company": {"type": "string", "description": "organisation name"}},
            "required": ["domain", "type", "sells_similar_products", "company"]}}}, "required": ["domains"]}
        raw, _ = provider.json(LABEL_SYSTEM, user, schema, tag="labels-v1")
        for d in raw.get("domains", []):
            dom = d.get("domain", "").lower().removeprefix("www.")
            if dom not in {i["domain"] for i in chunk}:
                continue
            rec = {"label": d.get("type", "Commercial"), "similar": bool(d.get("sells_similar_products")),
                   "company": _no_dashes(d.get("company", ""))}
            out[dom] = rec
            store_db.execute("INSERT OR REPLACE INTO domain_labels VALUES (?,?,?,?)",
                             (dom, rec["label"], int(rec["similar"]), rec["company"]))
        store_db.commit()
    return out


# ---------------------------------------------------------------------------
# queries

QUERY_SYSTEM = """You propose Google searches for B2B blog articles. For each article give the 2 searches
a buyer or engineer would most likely type when this article should be one of the best answers.
Rules: 2 to 6 words, lower case, no brand or product names. Use the short, common phrasing most
people actually type (for example "agv vs amr", "what is a cobot"), not a paraphrase or a summary of
the article. Avoid formal or rare words that nobody puts in a search box.
Also give one alternative phrasing of the first search that people also commonly type, with the same
meaning. Write in English. Do not use em dashes."""
QUERY_TAG = "queries-v2"


def generate_queries(provider: Provider, articles: list, judgments: dict[str, dict]) -> list[dict]:
    lines = []
    for a in articles:
        j = judgments.get(a.id, {})
        lines.append(f"- id: {a.id}\n  title: {a.title}\n  topic: {j.get('topic', '')}\n"
                     f"  subtopics: {', '.join(j.get('subtopics', [])[:6])}\n  stage: {j.get('stage', '')}")
    schema = {"type": "object", "properties": {"articles": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "queries": {"type": "array", "items": {"type": "string"}},
        "alternative": {"type": "string"}}, "required": ["id", "queries", "alternative"]}}}, "required": ["articles"]}
    raw, _ = provider.json(QUERY_SYSTEM, "ARTICLES:\n" + "\n".join(lines), schema, tag=QUERY_TAG)
    valid = {a.id for a in articles}
    out = []
    for item in raw.get("articles", []):
        if item.get("id") not in valid:
            continue
        qs = [q.strip().lower() for q in item.get("queries", []) if q.strip()][:2]
        for k, q in enumerate(qs):
            out.append({"article_id": item["id"], "query": q, "kind": "main", "variant_of": None})
        alt = (item.get("alternative") or "").strip().lower()
        if qs and alt and alt != qs[0]:
            out.append({"article_id": item["id"], "query": alt, "kind": "variant", "variant_of": qs[0]})
    return out


QUERY_FIELDS = ["use", "query", "source", "article_id", "kind", "variant_of"]


def query_candidates(*, store, run_id: int, topic: dict, provider: Provider, serp, seeds: int = 0,
                     log=print) -> list[dict]:
    """Searches to review before an audit: the AI's proposals, plus what Google itself suggests
    ("People also ask" and related searches) for them. Suggestions come from searches already in
    the cache, or from the first `seeds` proposals searched now (those searches then count as
    audited, so nothing is wasted)."""
    articles = [a for a in store.articles(run_id) if a.id in set(topic["members"])]
    proposed = generate_queries(provider, articles, store.judgments(run_id))
    rows = [{"use": "x", **q, "source": "AI proposal"} for q in proposed]
    seen = {r["query"] for r in rows}
    searched = 0
    for q in [r for r in rows if r["kind"] == "main"]:
        res = serp.cached_result(q["query"])
        if res is None and searched < seeds:
            try:
                res = serp.search(q["query"])
                searched += 1
                log(f"  searched '{q['query']}' for suggestions")
            except Exception as e:                 # budget or API error: keep what we have
                log(f"  stopped searching: {e}")
                seeds = searched
        if not res:
            continue
        for kind, items in (("People also ask", res.get("related_questions", [])),
                            ("Related search", res.get("related_searches", []))):
            for s in items:
                s = s.strip().rstrip("?").lower() if kind == "Related search" else s.strip()
                if s and s.lower() not in seen:
                    seen.add(s.lower())
                    rows.append({"use": "", "query": s, "source": f"Google: {kind} for '{q['query']}'",
                                 "article_id": q["article_id"], "kind": "main", "variant_of": None})
    return rows


def write_query_sheet(rows: list[dict], path) -> None:
    import csv
    from pathlib import Path
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=QUERY_FIELDS, extrasaction="ignore", delimiter=";")
        w.writeheader()
        for r in rows:
            w.writerow({k: (r.get(k) or "") for k in QUERY_FIELDS})


def read_query_sheet(path) -> list[dict]:
    """The reviewed list: only rows marked in the 'use' column are searched."""
    import csv
    with open(path, encoding="utf-8-sig") as f:
        sample = f.read(2048); f.seek(0)
        rows = list(csv.DictReader(f, delimiter=";" if sample.count(";") >= sample.count(",") else ","))
    out = []
    for r in rows:
        if not (r.get("use") or "").strip() or not (r.get("query") or "").strip():
            continue
        out.append({"article_id": (r.get("article_id") or "").strip() or None,
                    "query": r["query"].strip(),
                    "kind": (r.get("kind") or "main").strip() or "main",
                    "variant_of": (r.get("variant_of") or "").strip() or None})
    kept = {q["query"] for q in out}
    for q in out:                                  # a variant whose original was dropped stands alone
        if q["variant_of"] and q["variant_of"] not in kept:
            q["kind"], q["variant_of"] = "main", None
    return out


# ---------------------------------------------------------------------------
# mentions and coverage

MENTION_SYSTEM = """You read AI-generated search answers and list every company, brand or product name
that is mentioned in the text. Only names that appear in the text. Write in English."""


def extract_mentions(provider: Provider, texts: dict[str, str]) -> dict[str, list[str]]:
    if not texts:
        return {}
    user = "\n\n".join(f"ANSWER {k}:\n{v[:2500]}" for k, v in texts.items())
    schema = {"type": "object", "properties": {"answers": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "names": {"type": "array", "items": {"type": "string"}}},
        "required": ["id", "names"]}}}, "required": ["answers"]}
    raw, _ = provider.json(MENTION_SYSTEM, user, schema, tag="mentions-v1")
    return {a["id"]: [n.strip() for n in a.get("names", []) if n.strip()] for a in raw.get("answers", [])
            if a.get("id") in texts}


COVERAGE_SYSTEM = """You compare a blog article with the AI Overview answers Google shows for the searches the
article targets. List the main subtopics the AI answers cover (at most 8) and say for each whether the
article covers it: covered, partly, or missing. Add a short note for partly and missing.
Write in English. Do not use em dashes."""


def coverage(provider: Provider, article, aio_texts: list[str]) -> dict:
    user = ("AI OVERVIEW ANSWERS:\n" + "\n---\n".join(t[:2500] for t in aio_texts) +
            f"\n\nARTICLE: {article.title}\n{render(article, 3500)}")
    schema = {"type": "object", "properties": {"subtopics": {"type": "array", "items": {"type": "object", "properties": {
        "subtopic": {"type": "string"}, "status": {"type": "string", "enum": ["covered", "partly", "missing"]},
        "note": {"type": "string"}}, "required": ["subtopic", "status", "note"]}}}, "required": ["subtopics"]}
    raw, model = provider.json(COVERAGE_SYSTEM, user, schema, tag="coverage-v1")
    subs = [{"subtopic": _no_dashes(s["subtopic"]), "status": s["status"], "note": _no_dashes(s.get("note", ""))}
            for s in raw.get("subtopics", [])][:8]
    if not subs:
        return {"subtopics": [], "score": None, "model": model}
    share = sum(1 if s["status"] == "covered" else .5 if s["status"] == "partly" else 0 for s in subs) / len(subs)
    return {"subtopics": subs, "share": round(share, 2), "score": 2 if share >= .75 else 1 if share >= .4 else 0,
            "model": model}


# ---------------------------------------------------------------------------

def _find_names(text: str, names: list[str]) -> list[str]:
    return [n for n in names if n and re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", text, re.I)]


def audit_topic(*, store, run_id: int, topic: dict, provider: Provider, serp, brand: BrandProfile,
                log=print, queries: list[dict] | None = None, refresh: bool = False) -> dict:
    """`queries`: a reviewed list (see read_query_sheet). `refresh`: search again even when a
    cached result exists, to get today's AI Overviews."""
    articles = [a for a in store.articles(run_id) if a.id in set(topic["members"])]
    judgments = store.judgments(run_id)
    saved = (store.get_audit(run_id, f"topic:{topic['id']}") or {}).get("queries")
    queries = queries or saved or generate_queries(provider, articles, judgments)
    log(f"{len(queries)} queries for {len(articles)} articles")

    results, errors = {}, []
    for q in queries:
        if q["query"] in results:
            continue
        try:
            results[q["query"]] = serp.search(q["query"], refresh=True) if refresh else serp.search(q["query"])
            r = results[q["query"]]
            log(f"  {q['query']}: AI Overview {'yes' if r['ai_overview']['present'] else 'no'}")
        except BudgetExceeded:
            log("  search budget reached: stopping here (results so far are kept)")
            break
        except SerpError as e:
            errors.append(f"{q['query']}: {e}")
            log(f"  {q['query']}: error {e}")

    # labels for every domain seen
    seen = {}
    for r in results.values():
        for ref in r["ai_overview"]["references"]:
            if is_google(ref["domain"]):
                continue
            seen.setdefault(ref["domain"], {"domain": ref["domain"], "title": ref["title"], "snippet": ""})
        for o in r["organic"]:
            seen.setdefault(o["domain"], {"domain": o["domain"], "title": o["title"], "snippet": o["snippet"]})
    labels: dict[str, dict] = {}
    unknown = []
    for d, it in seen.items():
        lab, comp = rule_label(d, brand)
        if lab:
            labels[d] = {"label": lab, "competitor": comp, "similar": lab == "Competitor", "company": comp or ""}
        else:
            unknown.append(it)
    if unknown:
        for d, rec in label_domains(provider, unknown, brand, store.db).items():
            comp = competitor_by_name(brand, rec.get("company") or "", d)
            labels[d] = {**rec, "competitor": comp, **({"label": "Competitor"} if comp else {})}

    comp_names = [c.name for c in brand.competitors] + [p for c in brand.competitors for p in c.products]
    texts = {str(i): r["ai_overview"]["text"] for i, r in enumerate(results.values()) if r["ai_overview"]["text"]}
    mentions_llm = extract_mentions(provider, texts) if texts else {}

    per_query = []
    for i, (q, r) in enumerate(results.items()):
        aio = r["ai_overview"]
        refs = [{**ref, **labels.get(ref["domain"], {"label": "Commercial", "competitor": None})}
                for ref in aio["references"] if not is_google(ref["domain"])]
        brand_refs = [x for x in refs if x["label"] == "Brand"]
        org_brand = next((o["position"] for o in r["organic"] if brand.owns(o["domain"])), None)
        named = mentions_llm.get(str(i), [])
        per_query.append({
            "query": q,
            "articles": sorted({x["article_id"] for x in queries if x["query"] == q and x.get("article_id")}),
            "kind": next(x["kind"] for x in queries if x["query"] == q),
            "variant_of": next((x["variant_of"] for x in queries if x["query"] == q), None),
            "aio_present": aio["present"], "aio_loaded": aio["loaded"], "aio_text": aio["text"],
            "references": refs,
            "brand_cited": bool(brand_refs),
            "brand_ref_rank": brand_refs[0]["index"] + 1 if brand_refs and brand_refs[0]["index"] is not None else None,
            "brand_named_in_text": bool(_find_names(aio["text"], [brand.name, brand.full_name] + brand.products)),
            "brand_organic_position": org_brand,
            "competitors_cited": sorted({x["competitor"] for x in refs if x.get("competitor")}),
            "competitors_named": sorted(set(_find_names(aio["text"], comp_names))),
            "other_names": [n for n in named if not _find_names(n, [brand.name, brand.full_name] + brand.products + comp_names)],
            "organic": [{**o, "label": labels.get(o["domain"], {}).get("label")} for o in r["organic"]],
            "related_questions": r["related_questions"],
        })

    # share of voice over all AI Overview references
    sov = Counter()
    for pq in per_query:
        for ref in pq["references"]:
            sov[ref["competitor"] if ref.get("competitor") else ref["label"]] += 1
    # stability between phrasings
    stability = []
    by_q = {pq["query"]: pq for pq in per_query}
    for pq in per_query:
        if pq["kind"] == "variant" and pq["variant_of"] in by_q:
            a, b = by_q[pq["variant_of"]], pq
            da, db = {x["domain"] for x in a["references"]}, {x["domain"] for x in b["references"]}
            stability.append({"query": a["query"], "variant": b["query"],
                              "same_presence": a["aio_present"] == b["aio_present"],
                              "source_overlap": round(len(da & db) / len(da | db), 2) if da | db else None,
                              "brand_cited": [a["brand_cited"], b["brand_cited"]]})
    # suggested competitors: vendors of similar products cited in AI answers but not declared
    suggested = Counter()
    for pq in per_query:
        for ref in pq["references"]:
            if ref["label"] == "Commercial" and ref.get("similar") and not brand.owns(ref["domain"]):
                suggested[(ref.get("company") or ref["domain"], ref["domain"])] += 1

    # coverage per article
    cov = {}
    for a in articles:
        own = [pq["aio_text"] for pq in per_query if a.id in pq["articles"] and pq["kind"] == "main" and pq["aio_text"]]
        if own:
            cov[a.id] = coverage(provider, a, own)
            log(f"  coverage checked: {a.title[:60]}")

    with_aio = [pq for pq in per_query if pq["aio_present"]]
    audit = {
        "topic": {"id": topic["id"], "name": topic.get("name") or topic.get("label"), "members": topic["members"]},
        "market": {"gl": brand.gl, "hl": brand.hl},
        "queries": queries,
        "results": per_query,
        "summary": {
            "queries": len(per_query),
            "with_ai_overview": len(with_aio),
            "brand_cited": sum(pq["brand_cited"] for pq in with_aio),
            "brand_named": sum(pq["brand_named_in_text"] for pq in with_aio),
            "brand_in_top10": sum(pq["brand_organic_position"] is not None for pq in per_query),
            "share_of_voice": dict(sov.most_common()),
            "competitors_cited": dict(Counter(c for pq in per_query for c in pq["competitors_cited"]).most_common()),
            "suggested_competitors": [{"company": k[0], "domain": k[1], "citations": v} for k, v in suggested.most_common(10)],
        },
        "stability": stability,
        "coverage": cov,
        "errors": errors,
        "searches_used": serp.used, "searches_cached": serp.cached,
    }
    store.save_audit(run_id, f"topic:{topic['id']}", audit)
    return audit


# ---------------------------------------------------------------------------
# brand ambiguity

AMBIG_SYSTEM = """You check whether Google results for a search are about a specific company.
For each numbered result say if it is about the company (or its products), and if not, what it is
about in 1 to 4 words (for example "space station", "payment system", "Russian word"). Do the same for
the AI Overview text if one is given. Write in English. Do not use em dashes."""


def brand_check(*, store, run_id: int, provider: Provider, serp, brand: BrandProfile, log=print) -> dict:
    names = brand.ambiguity_names or [brand.name]
    rows = []
    for name in names:
        for qual in [""] + brand.qualifiers:
            q = f"{name} {qual}".strip()
            try:
                r = serp.search(q)
            except BudgetExceeded:
                log("  search budget reached: stopping here")
                break
            except SerpError as e:
                log(f"  {q}: error {e}")
                continue
            items = [f"{k}. {o['domain']} | {o['title']} | {o['snippet'][:150]}" for k, o in enumerate(r["organic"])]
            user = (f"COMPANY: {brand.full_name} ({brand.name}), website {', '.join(brand.domains)}, "
                    f"products: {', '.join(brand.products)}\nSEARCH: {q}\n\nRESULTS:\n" + "\n".join(items) +
                    (f"\n\nAI OVERVIEW:\n{r['ai_overview']['text'][:2500]}" if r["ai_overview"]["text"] else "\n\nAI OVERVIEW: none"))
            schema = {"type": "object", "properties": {
                "results": {"type": "array", "items": {"type": "object", "properties": {
                    "n": {"type": "integer"}, "about_company": {"type": "boolean"}, "meaning": {"type": "string"}},
                    "required": ["n", "about_company", "meaning"]}},
                "ai_overview_relation": {"type": "string", "enum": ["main_topic", "mentioned", "absent"],
                                         "description": "main_topic if the AI Overview is mainly about the company; "
                                                        "mentioned if it is mainly about something else and the company "
                                                        "appears only as one of several meanings; absent otherwise"},
                "ai_overview_meaning": {"type": "string", "description": "what the AI Overview is mainly about"}},
                "required": ["results", "ai_overview_relation", "ai_overview_meaning"]}
            raw, _ = provider.json(AMBIG_SYSTEM, user, schema, tag="ambiguity-v2")
            res = raw.get("results", [])
            for x in res:   # the brand's own domain is always about the brand
                if 0 <= x.get("n", -1) < len(r["organic"]) and brand.owns(r["organic"][x["n"]]["domain"]):
                    x["about_company"] = True
            others = [_no_dashes(x.get("meaning", "")).lower() for x in res if not x.get("about_company")]
            share = sum(1 for x in res if x.get("about_company")) / len(res) if res else None
            rows.append({"query": q, "qualifier": qual or None, "results": len(res),
                         "brand_share": round(share, 2) if share is not None else None,
                         "aio_present": r["ai_overview"]["present"],
                         "aio_relation": raw.get("ai_overview_relation") if r["ai_overview"]["text"] else None,
                         "aio_brand_cited": any(brand.owns(x["domain"]) for x in r["ai_overview"]["references"]),
                         "aio_meaning": _no_dashes(raw.get("ai_overview_meaning", "")),
                         "other_meanings": dict(Counter(m for m in others if m).most_common())})
            log(f"  {q}: {round(100 * share) if share is not None else '?'}% of results about the brand")
    base = [r for r in rows if not r["qualifier"]]
    ranked = sorted([r for r in rows if r["qualifier"]], key=lambda r: (-(r["brand_share"] or 0), len(r["qualifier"])))
    meanings = Counter()
    for r in rows:
        meanings.update(r["other_meanings"])
    data = {"rows": rows, "baseline": base, "qualifier_ranking": ranked,
            "visibility_competitors": dict(meanings.most_common(12)),
            "searches_used": serp.used, "searches_cached": serp.cached}
    store.save_audit(run_id, "brand", data)
    return data
