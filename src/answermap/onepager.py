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


def ai_answers(audit: dict, brand: str, earlier: dict | None = None, dates: tuple = ()) -> dict:
    """Who the AI Overviews cite, set against where the brand ranks in the classic results."""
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
    rows = [{"query": r["query"], "aio": r["aio_present"], "rank": r["brand_organic_position"],
             "cited": r["brand_cited"], "competitors": r["competitors_cited"]} for r in audit["results"]]
    return {"searches": len(audit["results"]), "with_aio": len(res), "cited": len(cited), "top10": len(top10),
            "cited_and_top": len(cited_and_top), "absent": [r["query"] for r in absent],
            "lead": lead, "stable_note": stable_note, "rows": rows,
            "positions": sorted(r["brand_organic_position"] for r in cited_and_top)}


def no_sources(store: Store, run_id: int) -> dict:
    checks = store.checks(run_id)
    arts = {a.id: a for a in store.articles(run_id)}
    scored = [aid for aid in arts if (checks.get(aid) or {}).get("external_sources", {}).get("score") is not None]
    zero = [aid for aid in scored if checks[aid]["external_sources"]["score"] == 0]
    return {"total": len(scored), "zero": len(zero), "examples": [arts[a].title for a in zero[:2]]}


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
@page { size: A4; margin: 13mm 16mm 11mm; }
* { box-sizing: border-box; }
body { font: 9.5pt/1.4 "Segoe UI", Inter, Arial, sans-serif; color: #1d2433; margin: 0; }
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
table { width: 100%; border-collapse: collapse; font-size: 8pt; margin: 4px 0 6px; }
th { text-align: left; font-weight: 600; color: #5b6475; border-bottom: 1px solid #1d2433; padding: 3px 6px 3px 0; }
td { border-bottom: 1px solid #eceff4; padding: 2.5px 6px 2.5px 0; }
"""


COUNTRIES = {"us": "the United States", "dk": "Denmark", "gb": "the United Kingdom", "de": "Germany",
             "se": "Sweden", "no": "Norway"}


def build_onepager(store: Store, run_id: int, *, brand: str, cfg: dict, earlier_run: int | None = None,
                   gl: str = "us") -> str:
    run = store.db.execute("SELECT created_at FROM runs WHERE id = ?", (run_id,)).fetchone()
    date = datetime.fromisoformat(run[0]).strftime("%d %B %Y") if run else ""
    audit = _topic_audit(store, run_id)
    earlier = _topic_audit(store, earlier_run) if earlier_run else None
    src, cp = no_sources(store, run_id), copied(store, run_id)
    n_articles = src["total"]
    findings = []

    table = ""
    if audit:
        f = ai_answers(audit, brand, earlier, dates=(_run_date(store, earlier_run), _run_date(store, run_id)))
        topic = (audit.get("topic") or {}).get("name") or "one topic"
        topic = f"the blog's “{topic}” topic" if topic != "one topic" else topic
        lead = (f"{f['lead'][0]} is cited in {f['lead'][1]} of them" if f["lead"] else "other companies are cited instead")
        pos = ", ".join(f"#{p}" for p in f["positions"])
        every = "every time" if f["with_aio"] == f["searches"] else f"for {f['with_aio']} of them"
        ranked_not_cited = f["top10"] - f["cited_and_top"]
        all_cited_ranked = f["cited"] == f["cited_and_top"]
        findings.append({
            "n": f"{f['cited']}/{f['with_aio']}", "n_label": "AI answers citing " + brand,
            "title": (f"Google's AI answers cite {brand} only where it ranks on page one" if all_cited_ranked
                      else f"Google's AI answers cite {brand} in {f['cited']} of {f['with_aio']} searches"),
            "text": (f"Across {f['searches']} searches on {esc(topic)}, Google showed an AI Overview {every}. "
                     f"{brand} is cited in {f['cited']}"
                     + (f", and in each of those it also ranks in the top 10 ({pos})" if all_cited_ranked else "")
                     + (f"; it ranks but is not cited in {ranked_not_cited} more" if ranked_not_cited else "")
                     + f". In the {len(f['absent'])} searches where it is not in the top 10, it is not cited; {lead}. "
                     "Here, being cited goes with ranking: the opening is in the searches the blog does not rank for yet."),
            "ev": (f["stable_note"] + "." if f["stable_note"] else "Every search is listed below."),
        })
        tr = "".join(
            f"<tr><td>{esc(r['query'])}</td><td>{'#' + str(r['rank']) if r['rank'] else '&ndash;'}</td>"
            f"<td>{'Yes' if r['cited'] else ('No' if r['aio'] else 'No AI answer')}</td>"
            f"<td>{esc(', '.join(r['competitors'])) or '&ndash;'}</td></tr>"
            for r in sorted(f["rows"], key=lambda r: (not r["cited"], r["rank"] or 99)))
        table = (f"<h3>The {f['searches']} searches behind the first finding</h3><table><thead><tr><th>Search</th><th>{esc(brand)} rank</th><th>{esc(brand)} cited in AI answer</th>"
                 f"<th>Listed competitors cited</th></tr></thead><tbody>{tr}</tbody></table>")
    if src["total"]:
        findings.append({
            "n": f"{src['zero']}/{src['total']}", "n_label": "articles with no outside source",
            "title": f"{src['zero']} of {src['total']} articles link to no outside source",
            "text": ("No study, standard, public body or trade publication: claims rest on the company's word. "
                     "Research on generative search (Aggarwal et al., 2024) found that citing sources makes content "
                     "more likely to appear in AI answers."),
            "ev": ("Counted from every link in each article's text, leaving out the company's own sites, social "
                   "networks and competitors. Examples: " + "; ".join(f"“{esc(t)}”" for t in src["examples"]) + "."),
        })
    if cp:
        c = cp[0]
        others = len(cp) - 1
        findings.append({
            "n": str(len(cp)), "n_label": "pairs of articles sharing passages",
            "title": f"{len(cp)} pair{'s' if len(cp) != 1 else ''} of articles publish the same passages word for word",
            "text": (f"“{esc(c['a'])}” and “{esc(c['b'])}” share {c['words']} words verbatim"
                     + (f"; {others} other pair{'s' if others != 1 else ''} repeat shorter passages" if others else "")
                     + ". When two pages carry the same text, search engines usually show one of them, and an AI "
                       "answer cites at most one."),
            "ev": "Exact matches after ignoring spacing and capitals; standard calls to action and author boxes are not counted.",
        })

    name, contact, demo = cfg.get("name", ""), cfg.get("contact", ""), cfg.get("demo_url", "")
    body = "".join(f"""
      <div class="f"><div class="n">{esc(x['n'])}<small>{esc(x['n_label'])}</small></div>
        <div><h2>{esc(x['title'])}</h2><p>{x['text']}</p><p class="ev">{x['ev']}</p></div></div>""" for x in findings)
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{esc(brand)} blog: three findings</title>
<style>{CSS}</style></head><body>
<div class="top"><b>AnswerMap audit</b><span>{esc(date)}</span></div>
<h1>{esc(brand)}'s blog and Google's AI answers: three findings</h1>
<p class="lede">An independent audit of {n_articles} English articles on the {esc(brand)} blog, and of the AI Overviews Google shows for searches on one of its topics. Each finding below can be checked against the pages it names.</p>
{body}
{table}
<div class="meta">
<p><b>Method.</b> Articles are read from the public sitemap, respecting robots.txt. Links and repeated text are counted by code; Google results and AI Overviews come from SerpApi, as seen from {esc(COUNTRIES.get(gl, gl.upper()))} in English.</p>
<p><b>Limits.</b> One topic and {audit and len(audit['results']) or 0} searches, not the whole blog; AI Overviews change with time and wording, so these are observations on the dates shown, not fixed rankings.</p>
<p>Full interactive results: {f'<a href="{esc(demo)}">{esc(demo.replace("https://", ""))}</a>' if demo else ''}{f' &middot; {esc(name)}' if name else ''}{f' &middot; {esc(contact)}' if contact else ''}</p>
</div></body></html>"""
