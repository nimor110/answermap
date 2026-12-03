"""Human validation: a sheet for manual scoring, and agreement with the tool.

The sheet does NOT show the tool's scores, so the reviewer is not influenced.
After filling it in, `compare` measures how often the tool agrees.
"""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from .principles import Principles
from .storage import Store

SKIP = {"structured_data", "query_match", "ai_overview_coverage"}  # not judged by reading


def _criteria(principles: Principles, only: list[str] | None = None):
    if only:
        return [principles.get(cid) for cid in only]
    return [c for c in principles.criteria if c.id not in SKIP]


LEVELS = {"missing": 0, "partial": 1, "good": 2, "0": 0, "1": 1, "2": 2}


def disagreements(store: Store, run_id: int) -> dict[str, list[str]]:
    """Articles where the code check and the AI reading gave different scores."""
    out: dict[str, list[str]] = {}
    for aid, crits in store.checks(run_id).items():
        for cid, r in crits.items():
            d = r.get("details") or {}
            if "llm_score" in d and d.get("code_score") is not None and d["llm_score"] != d["code_score"]:
                out.setdefault(aid, []).append(cid)
    return out


def pick_sample(store: Store, run_id: int, n: int, max_words: int = 2500) -> list:
    """Spread the sample over the score range and over clusters. A few articles where code and AI
    disagree come first (they test the scoring hardest); very long articles are avoided when possible."""
    rows = [r for r in store.article_rows(run_id) if r["included"]]
    short = [r for r in rows if (r["word_count"] or 0) <= max_words]
    rows = short if len(short) >= n else rows
    summaries = store.summaries(run_id)
    m = store.get_map(run_id) or {}
    cluster = {nd["id"]: nd["cluster"] for nd in m.get("nodes", [])}
    rows.sort(key=lambda r: (summaries.get(r["article_id"], {}).get("score_pct") or 0))
    dis = disagreements(store, run_id)
    first = [r for r in rows if r["article_id"] in dis][: max(1, n // 3)]
    rows = [r for r in rows if r not in first]
    n -= len(first)
    picked, used_clusters = list(first), {cluster.get(r["article_id"]) for r in first}
    step = max(1, len(rows) // n)
    for k in range(0, len(rows), step):
        window = rows[k:k + step]
        choice = next((r for r in window if cluster.get(r["article_id"]) not in used_clusters), window[0])
        picked.append(choice)
        used_clusters.add(cluster.get(choice["article_id"]))
        if len(picked) == n + len(first):
            break
    return picked


def make_sheet(store: Store, run_id: int, principles: Principles, out: Path, n: int = 10,
               criteria: list[str] | None = None) -> Path:
    crit = _criteria(principles, criteria)
    wb = Workbook()
    ws = wb.active
    ws.title = "Scores"
    head = ["article_id", "Article", "URL"] + [c.name for c in crit] + ["Notes"]
    ws.append(head)
    for r in pick_sample(store, run_id, n):
        ws.append([r["article_id"], r["title"], r["url"]] + [None] * len(crit) + [None])

    bold = Font(bold=True)
    fill = PatternFill("solid", fgColor="EEF2FB")
    for cell in ws[1]:
        cell.font = bold
        cell.fill = fill
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    ws.row_dimensions[1].height = 48
    ws.column_dimensions["A"].hidden = True
    ws.column_dimensions["B"].width = 46
    ws.column_dimensions["C"].width = 18
    for i in range(len(crit)):
        ws.column_dimensions[ws.cell(1, 4 + i).column_letter].width = 15
    ws.column_dimensions[ws.cell(1, 4 + len(crit)).column_letter].width = 40
    for row in range(2, ws.max_row + 1):
        url = ws.cell(row, 3).value
        if url:
            ws.cell(row, 3).hyperlink = url
            ws.cell(row, 3).value = "open article"
            ws.cell(row, 3).font = Font(color="2F5BD3", underline="single")
        ws.cell(row, 2).alignment = Alignment(wrap_text=True, vertical="top")
    dv = DataValidation(type="list", formula1='"Missing,Partial,Good"', allow_blank=True,
                        error="Choose Missing, Partial or Good", errorTitle="Level")
    ws.add_data_validation(dv)
    first, last = ws.cell(2, 4).coordinate, ws.cell(ws.max_row, 3 + len(crit)).coordinate
    dv.add(f"{first}:{last}")
    ws.freeze_panes = "D2"

    guide = wb.create_sheet("Guide")
    guide.append(["How to use", "Open each article, read it, and choose Missing, Partial or Good for each "
                  "criterion, using the descriptions below. Leave a cell empty if you are not sure, and write "
                  "anything that strikes you in Notes. The tool's own scores are hidden on purpose, so your "
                  "judgement is independent."])
    guide.append([])
    guide.append(["Criterion", "What it means", "Missing", "Partial", "Good"])
    for c in crit:
        guide.append([c.name, c.description, c.scale.get(0, ""), c.scale.get(1, ""), c.scale.get(2, "")])
    for cell in guide[3]:
        cell.font = bold
        cell.fill = fill
    for col, w in zip("ABCDE", (30, 60, 32, 32, 32)):
        guide.column_dimensions[col].width = w
    for row in guide.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out


def compare(store: Store, run_id: int, principles: Principles, sheet: Path) -> dict:
    """Agreement between the reviewer's scores and the tool's scores."""
    ws = load_workbook(sheet)["Scores"]
    names = [c.value for c in ws[1]][3:]
    by_name = {c.name: c for c in principles.criteria}
    crit = [by_name[nm] for nm in names if nm in by_name]
    checks = store.checks(run_id)
    per = {c.id: {"exact": 0, "within_one": 0, "n": 0} for c in crit}
    for row in ws.iter_rows(min_row=2, values_only=True):
        aid = row[0]
        if not aid:
            continue
        for i, c in enumerate(crit):
            human = row[3 + i]
            tool = (checks.get(aid, {}).get(c.id) or {}).get("score")
            if human in (None, "") or tool is None:
                continue
            human = LEVELS.get(str(human).strip().lower())
            if human is None:
                continue
            per[c.id]["n"] += 1
            per[c.id]["exact"] += int(human == tool)
            per[c.id]["within_one"] += int(abs(human - tool) <= 1)
    total_n = sum(v["n"] for v in per.values())
    return {
        "per_criterion": {k: {**v, "agreement": round(v["exact"] / v["n"], 2) if v["n"] else None}
                          for k, v in per.items()},
        "overall_agreement": round(sum(v["exact"] for v in per.values()) / total_n, 2) if total_n else None,
        "pairs": total_n,
    }
