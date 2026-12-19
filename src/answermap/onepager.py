"""One-page summary of an audit, for a first contact with a company.

Three findings with their numbers and the evidence behind them, one line on method, one on limits,
and the link to the full demo. Only facts the tool can show: no overall score, nothing that depends
on how the tool groups articles. When an earlier run of the same site is given, the AI-answer
finding is reported only for searches whose result held on both dates.
"""

from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path

import yaml

from .storage import Store

esc = html.escape


def load_outreach(path: str | Path = "outreach.yaml") -> dict:
    p = Path(path)
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}


def _topic_audit(store: Store, run_id: int) -> dict | None:
    rows = store.db.execute("SELECT kind FROM audits WHERE run_id = ? AND kind LIKE 'topic:%'", (run_id,)).fetchall()
    audits = [store.get_audit(run_id, r[0]) for r in rows]
    audits = [a for a in audits if a and a.get("results")]
    return max(audits, key=lambda a: len(a["results"])) if audits else None


def _day(stamp: str | None) -> str:
    try:
        return datetime.fromisoformat(stamp[:10]).strftime("%d %B").lstrip("0")
    except (TypeError, ValueError):
        return ""


def _run_date(store: Store, run_id: int | None) -> str | None:
    row = store.db.execute("SELECT created_at FROM runs WHERE id = ?", (run_id,)).fetchone() if run_id else None
    return row[0] if row else None


def ai_answers(audit: dict, brand: str, earlier: dict | None = None, dates: tuple = (),
               drop: dict | None = None) -> dict:
    """Who the AI Overviews cite, set against where the brand ranks in the classic results.
    `drop`: searches left out after review (query -> reason), e.g. a term that means something
    else in the market searched."""
    drop = drop or {}
    audit = {**audit, "results": [r for r in audit["results"] if r["query"] not in drop]}
    res = [r for r in audit["results"] if r["aio_present"]]
    stable_note = None
    if earlier:
        before = {r["query"]: r for r in earlier.get("results", [])}
        same = [r for r in res if r["query"] in before and before[r["query"]]["aio_present"]
                and before[r["query"]]["brand_cited"] == r["brand_cited"]]
        common = [r for r in res if r["query"] in before]
        when = " and ".join(_day(d) for d in dates if d) or "two dates"
        stable_note = (f"Checked twice, on {when}: {len(same)} of the {len(common)} searches run both times gave the "
                       f"same result on whether {brand} is cited" if common else None)
    cited = [r for r in res if r["brand_cited"]]
    top10 = [r for r in res if r["brand_organic_position"]]
    cited_and_top = [r for r in cited if r["brand_organic_position"]]
    absent = [r for r in res if not r["brand_organic_position"] and not r["brand_cited"]]
    comp = {}
    for r in absent:                                    # who is cited where the brand is missing
        for c in r["competitors_cited"]:
            comp[c] = comp.get(c, 0) + 1
    lead = max(comp.items(), key=lambda kv: kv[1]) if comp else None
    every = {}                                          # who is cited across all the searches
    for r in res:
        for c in r["competitors_cited"]:
            every[c] = every.get(c, 0) + 1
    lead_all = max(every.items(), key=lambda kv: kv[1]) if every else None
    rows = [{"query": r["query"], "aio": r["aio_present"], "rank": r["brand_organic_position"],
             "cited": r["brand_cited"], "competitors": r["competitors_cited"]} for r in audit["results"]]
    return {"searches": len(audit["results"]), "with_aio": len(res), "cited": len(cited), "top10": len(top10),
            "cited_and_top": len(cited_and_top), "absent": [r["query"] for r in absent],
            "lead": lead, "lead_all": lead_all, "stable_note": stable_note, "rows": rows,
            "positions": sorted(r["brand_organic_position"] for r in cited_and_top)}


def no_sources(store: Store, run_id: int) -> dict:
    checks = store.checks(run_id)
    arts = {a.id: a for a in store.articles(run_id)}
    scored = [aid for aid in arts if (checks.get(aid) or {}).get("external_sources", {}).get("score") is not None]
    zero = [aid for aid in scored if checks[aid]["external_sources"]["score"] == 0]
    # examples: regular articles first (interviews and series posts rarely cite sources by nature)
    zero_sorted = sorted(zero, key=lambda a: arts[a].title.startswith("#"))
    return {"total": len(scored), "zero": len(zero), "examples": [arts[a].title for a in zero_sorted[:2]]}


def no_schema(store: Store, run_id: int) -> dict:
    """Articles whose page code carries no schema.org markup at all (not even breadcrumbs)."""
    arts = store.articles(run_id)
    none = [a for a in arts if not a.schema_types]
    return {"total": len(arts), "none": len(none), "examples": [a.title for a in none[:2]]}


# criteria that reflect editorial choices (a team may not want them), reported only in the full audit
EDITORIAL = {"key_takeaways", "faq_section", "question_headings", "comparison_tables"}
NOT_IN_SUMMARY = {"ai_overview_coverage", "query_match"}
# a sample of recent articles cannot show links to older ones, so this one is never called adequate here
SAMPLE_BOUND = {"internal_links"}
SHORT = {"title_clarity": "clear titles", "structured_data": "structured data", "sourced_statistics": "sourced figures",
         "neutrality": "a non-promotional tone", "definitions_examples": "definitions and examples",
         "answer_first": "answering first", "scannable_structure": "scannable structure",
         "external_sources": "outside sources", "internal_links": "internal links"}


def criteria_overview(store: Store, run_id: int, principles) -> dict:
    """Criteria met, at least in part, by most articles: missing in under a quarter of those scored."""
    checks = store.checks(run_id)
    adequate, total = [], 0
    for c in principles.criteria:
        if c.id in NOT_IN_SUMMARY:
            continue
        scores = [v[c.id]["score"] for v in checks.values() if (v.get(c.id) or {}).get("score") is not None]
        if not scores:
            continue
        total += 1
        if c.id not in EDITORIAL | SAMPLE_BOUND and scores.count(0) / len(scores) < 0.25:
            adequate.append(SHORT.get(c.id, c.name.lower()))
    return {"total": total, "adequate": adequate}


def copied(store: Store, run_id: int) -> list[dict]:
    m = store.get_map(run_id) or {}
    arts = {a.id: a for a in store.articles(run_id)}
    out = []
    for c in sorted(m.get("copied", []), key=lambda c: -c["words"]):
        a, b = arts.get(c["a"]), arts.get(c["b"])
        if a and b:
            out.append({"a": a.title, "b": b.title, "a_url": a.url, "b_url": b.url, "words": c["words"]})
    return out


CSS = """
@page { size: A4; margin: 11mm 15mm 9mm; }
* { box-sizing: border-box; }
body { font: 9.2pt/1.38 "Segoe UI", Inter, Arial, sans-serif; color: #1d2433; margin: 0; }
.top { display: flex; justify-content: space-between; align-items: baseline; border-bottom: 1.5px solid #1d2433; padding-bottom: 6px; }
.top b { font-size: 9pt; letter-spacing: .06em; text-transform: uppercase; }
.top span { font-size: 8.5pt; color: #5b6475; }
h1 { font-size: 17pt; line-height: 1.2; margin: 14px 0 6px; }
.lede { color: #3b4456; margin: 0 0 12px; }
.f { display: grid; grid-template-columns: 74px 1fr; gap: 12px; padding: 11px 0; border-top: 1px solid #dfe3ea; }
.n { font-size: 21pt; font-weight: 700; line-height: 1; }
.n small { display: block; font-size: 7.5pt; font-weight: 400; color: #5b6475; margin-top: 4px; line-height: 1.25; }
.f h2 { font-size: 11pt; margin: 0 0 3px; }
.f p { margin: 0 0 4px; }
.ev { font-size: 8.5pt; color: #5b6475; }
.meta { border-top: 1.5px solid #1d2433; margin-top: 8px; padding-top: 8px; font-size: 8.5pt; color: #3b4456; }
.meta p { margin: 0 0 4px; }
a { color: #1d4ed8; text-decoration: none; }
h3 { font-size: 9pt; margin: 10px 0 2px; border-top: 1px solid #dfe3ea; padding-top: 9px; }
table { width: 100%; border-collapse: collapse; font-size: 7.8pt; line-height: 1.25; margin: 4px 0 6px; }
th { text-align: left; font-weight: 600; color: #5b6475; border-bottom: 1px solid #1d2433; padding: 3px 6px 3px 0; }
td { border-bottom: 1px solid #eceff4; padding: 2.5px 6px 2.5px 0; }
"""


COUNTRIES = {"us": "the United States", "dk": "Denmark", "gb": "the United Kingdom", "de": "Germany",
             "se": "Sweden", "no": "Norway"}


def _list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def _possessive(name: str) -> str:
    return name + ("'" if name.endswith("s") else "'s")


def build_onepager(store: Store, run_id: int, *, brand: str, cfg: dict, earlier_run: int | None = None,
                   gl: str = "us", skip: tuple = (), principles=None, drop_queries: dict | None = None) -> str:
    """`skip`: findings left out after editorial review, e.g. ("copied",) when the repeated
    passages are templated notices (security advisories) that a reader would rightly dismiss."""
    run = store.db.execute("SELECT created_at FROM runs WHERE id = ?", (run_id,)).fetchone()
    date = datetime.fromisoformat(run[0]).strftime("%d %B %Y") if run else ""
    audit = _topic_audit(store, run_id)
    earlier = _topic_audit(store, earlier_run) if earlier_run else None
    src, cp = no_sources(store, run_id), copied(store, run_id)
    n_articles = src["total"]
    findings = []

    table = ""
    if audit:
        f = ai_answers(audit, brand, earlier, dates=(_run_date(store, earlier_run), _run_date(store, run_id)),
                       drop=drop_queries)
        dropped = " ".join(f"“{esc(q)}” was left out: {esc(why)}." for q, why in (drop_queries or {}).items())
        t = audit.get("topic") or {}
        topic = ("unbranded searches a buyer in this market might make" if str(t.get("id", "")).startswith("buyers-")
                 else f"searches on the blog's “{t['name']}” topic" if t.get("name") else "searches on one topic")
        lead = (f"{f['lead'][0]} is cited in {f['lead'][1]} of them" if f["lead"] else "other companies are cited instead")
        pos = ", ".join(f"#{p}" for p in f["positions"])
        every = "every time" if f["with_aio"] == f["searches"] else f"for {f['with_aio']} of them"
        ranked_not_cited = f["top10"] - f["cited_and_top"]
        cited_unranked = f["cited"] - f["cited_and_top"]
        absent = len(f["absent"])
        head = f"Across {f['searches']} {esc(topic)}, Google showed an AI Overview {every}. "
        if f["cited"] == 0:
            title = f"Google's AI answers did not cite {brand} in any of {f['with_aio']} searches"
            # here the count runs over all searches, so it matches the table below
            lead_all = (f"; {f['lead_all'][0]} is cited in {f['lead_all'][1]} of the {f['with_aio']}"
                        if f["lead_all"] else "")
            text = (head + (f"{brand} ranks in the top 10 for {f['top10']} of them, but no AI answer cites it"
                            if f["top10"] else f"{brand} is not in the top 10 for any of them, and no AI answer cites it")
                    + lead_all + ".")
        elif cited_unranked == 0 and absent:
            title = f"Google's AI answers cite {brand} only where it ranks on page one"
            text = (head + f"{brand} is cited in {f['cited']}, and in each of those it also ranks in the top 10 ({pos})"
                    + (f"; it ranks but is not cited in {ranked_not_cited} more" if ranked_not_cited else "")
                    + f". In the {absent} searches where it is not in the top 10, it is not cited; {lead}. "
                    "Here, being cited goes with ranking: the opening is in the searches the blog does not rank for yet.")
        else:
            title = f"Google's AI answers cite {brand} in {f['cited']} of {f['with_aio']} searches"
            text = (head + f"{brand} is cited in {f['cited']}"
                    + (f", including {cited_unranked} where it is not in the top 10 of the classic results"
                       if cited_unranked else "")
                    + (f"; it ranks but is not cited in {ranked_not_cited} more" if ranked_not_cited else "")
                    + (f". It is neither ranked nor cited in {absent}; {lead}." if absent else "."))
        if f["with_aio"]:
            findings.append({"n": f"{f['cited']}/{f['with_aio']}", "n_label": "AI answers citing " + brand,
                             "title": title, "text": text,
                             "ev": (f["stable_note"] + "." if f["stable_note"] else "Every search is listed below.")
                                   + (" " + dropped if dropped else "")})
        tr = "".join(
            f"<tr><td>{esc(r['query'])}</td><td>{'#' + str(r['rank']) if r['rank'] else '&ndash;'}</td>"
            f"<td>{'Yes' if r['cited'] else ('No' if r['aio'] else 'No AI answer')}</td>"
            f"<td>{esc(', '.join(r['competitors'])) or '&ndash;'}</td></tr>"
            for r in sorted(f["rows"], key=lambda r: (not r["cited"], r["rank"] or 99)))
        table = (f"<h3>The {f['searches']} searches behind the first finding</h3><table><thead><tr><th>Search</th><th>{esc(brand)} rank</th><th>{esc(brand)} cited in AI answer</th>"
                 f"<th>Listed competitors cited</th></tr></thead><tbody>{tr}</tbody></table>")
    if src["total"] and src["zero"] / src["total"] >= 0.5:      # only when it is the rule, not the exception
        findings.append({"strength": src["zero"] / src["total"],
            "n": f"{src['zero']}/{src['total']}", "n_label": "articles with no outside source",
            "title": f"{src['zero']} of {src['total']} articles link to no outside source",
            "text": ("No study, standard, public body or trade publication: claims rest on the company's word. "
                     "Research on generative search (Aggarwal et al., 2024) found that citing sources makes content "
                     "more likely to appear in AI answers."),
            "ev": ("Counted from every link in each article's text, leaving out the company's own sites, social "
                   "networks and competitors. Examples: " + "; ".join(f"“{esc(t)}”" for t in src["examples"]) + "."),
        })
    sch = no_schema(store, run_id)
    if sch["total"] and sch["none"] / sch["total"] >= 0.5 and "schema" not in skip:
        findings.append({"strength": sch["none"] / sch["total"],
            "n": f"{sch['none']}/{sch['total']}", "n_label": "articles with no structured data",
            "title": f"{sch['none']} of {sch['total']} articles carry no structured data",
            "text": ("The page code has no schema.org markup: nothing tells search engines and AI systems that the "
                     "page is an article, who wrote it, when, or what it is about. Google documents Article and "
                     "FAQ markup as a way to help it understand a page."),
            "ev": ("Read from the HTML each page sends; markup added later by a script, for example through a tag "
                   "manager, would not appear here. Examples: " + "; ".join(f"“{esc(t)}”" for t in sch["examples"]) + "."),
        })
    if cp and "copied" not in skip:
        c = cp[0]
        others = len(cp) - 1
        findings.append({"strength": 0.7,      # verbatim text: hard to dispute, but rarely the biggest issue
            "n": str(len(cp)), "n_label": "pairs of articles sharing passages",
            "title": (f"{len(cp)} pairs of articles publish the same passages word for word" if len(cp) != 1
                      else "Two articles publish the same passages word for word"),
            "text": (f"“{esc(c['a'])}” and “{esc(c['b'])}” share {c['words']} words verbatim"
                     + (f"; {others} other pair{'s' if others != 1 else ''} repeat shorter passages" if others else "")
                     + ". When two pages carry the same text, search engines usually show one of them, and an AI "
                       "answer cites at most one."),
            "ev": "Exact matches after ignoring spacing and capitals; standard calls to action and author boxes are not counted.",
        })

    # one page: the AI-answer finding plus the two strongest blog findings
    first = [x for x in findings if "strength" not in x]
    findings = first + sorted([x for x in findings if "strength" in x], key=lambda x: -x["strength"])[:3 - len(first)]
    also = ""
    if principles is not None:
        ov = criteria_overview(store, run_id, principles)
        if ov["total"]:
            met = (f" Most articles meet, at least in part, the criteria on {esc(_list(ov['adequate']))}, "
                   "so these are not reported here." if ov["adequate"] else "")
            also = (f"<p><b>Also checked.</b> Every article was scored on {ov['total']} content criteria.{met} "
                    "Criteria that reflect editorial choices, such as FAQs or summaries, and all other scores are "
                    "in the full audit, available on request.</p>")
    name, contact, demo = cfg.get("name", ""), cfg.get("contact", ""), cfg.get("demo_url", "")
    demo_case = cfg.get("demo_brand", "MiR")
    outreach = bool((store.audits(run_id).get("settings") or {}).get("outreach"))
    count = {1: "one finding", 2: "two findings", 3: "three findings"}.get(len(findings), f"{len(findings)} findings")
    body = "".join(f"""
      <div class="f"><div class="n">{esc(x['n'])}<small>{esc(x['n_label'])}</small></div>
        <div><h2>{esc(x['title'])}</h2><p>{x['text']}</p><p class="ev">{x['ev']}</p></div></div>""" for x in findings)
    scope = (f"the {n_articles} most recent English articles on the {esc(brand)} blog" if outreach
             else f"{n_articles} English articles on the {esc(brand)} blog")
    n_search = audit and len([r for r in audit["results"] if r["query"] not in (drop_queries or {})]) or 0
    demo_line = ""
    if demo:
        link = f'<a href="{esc(demo)}">{esc(demo.replace("https://", "").split("?")[0])}</a>'
        demo_line = (f"Full interactive results: {link}" if brand.lower() == demo_case.lower()
                     else f"Example of a full interactive audit, on another company's blog: {link}")
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{esc(brand)} blog: {count}</title>
<style>{CSS}</style></head><body>
<div class="top"><b>AnswerMap audit</b><span>{esc(date)}</span></div>
<h1>{esc(_possessive(brand))} blog and Google's AI answers: {count}</h1>
<p class="lede">An independent audit of {scope}, and of the AI Overviews Google shows for {n_search} related searches. Each finding below can be checked against the pages it names.</p>
{body}
{table}
<div class="meta">
{also}
<p><b>Method.</b> Articles are read from the public sitemap, respecting robots.txt. Links and repeated text are counted by code; Google results and AI Overviews come from SerpApi, as seen from {esc(COUNTRIES.get(gl, gl.upper()))} in English.</p>
<p><b>Limits.</b> {n_search} searches and {n_articles} articles, not the whole blog; AI Overviews change with time and wording, so these are observations on the dates shown, not fixed rankings.</p>
<p>{demo_line}{f' &middot; {esc(name)}' if name else ''}{(' &middot; ' + (f'<a href="{esc(contact)}">{esc(contact.replace("https://", "").replace("www.", "").rstrip("/"))}</a>' if contact.startswith("http") else esc(contact))) if contact else ''}</p>
</div></body></html>"""
