"""Command line interface.

    answermap crawl  --site https://example.com --include /blog/
    answermap ingest --folder ./articles
    answermap check  [--run N]
    answermap export [--run N] [--out exports/]
    answermap audit  --site https://example.com --include /blog/   (crawl + check + export)
    answermap runs
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from .connectors import LocalFolder, WebCrawler
from .pipeline import (build_content_map, check, export, export_map, ingest, judge, judge_all_titles,
                       name_map_clusters)
from .principles import load_principles
from .storage import Store


def _common(p: argparse.ArgumentParser):
    p.add_argument("--db", default="data/answermap.db", help="SQLite database path")
    p.add_argument("--principles", default="principles.yaml", help="Principles file")


def _find_topic(data: dict, wanted: str) -> dict | None:
    return next((c for c in data["clusters"] if str(c["id"]) == wanted or
                 wanted.lower() in (c.get("name") or c["label"]).lower()), None)


def _crawl_args(p: argparse.ArgumentParser):
    p.add_argument("--site", required=True, help="Site root, e.g. https://example.com")
    p.add_argument("--include", default="/blog/", help="Path prefix of the articles")
    p.add_argument("--sitemap", help="Sitemap URL (default: from robots.txt)")
    p.add_argument("--lang", default="en", help="Keep only articles in this language")
    p.add_argument("--limit", type=int, help="Max number of URLs")
    p.add_argument("--delay", type=float, default=2.0,
                   help="Seconds between requests (a longer Crawl-delay in robots.txt wins)")
    p.add_argument("--exclude", action="append", default=[], help="Regex of URLs to skip")
    p.add_argument("--keep-news", action="store_true", help="Keep posts that look like news/events")
    p.add_argument("--refresh", action="store_true", help="Ignore the HTML cache")
    p.add_argument("--label", help="Name for this run")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="answermap", description="GEO/SEO content audit")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("crawl", help="Crawl a blog from its sitemap"); _common(p); _crawl_args(p)
    p = sub.add_parser("audit", help="Crawl, check and export in one go"); _common(p); _crawl_args(p)
    p.add_argument("--out", default="exports")

    p = sub.add_parser("ingest", help="Read a local folder of .docx/.md/.html"); _common(p)
    p.add_argument("--folder", required=True)
    p.add_argument("--base-url", help="Site root used to resolve relative links")
    p.add_argument("--lang", help="Keep only articles in this language")
    p.add_argument("--label")

    p = sub.add_parser("check", help="Run the code checks on a run"); _common(p)
    p.add_argument("--run", type=int, help="Run id (default: latest)")

    p = sub.add_parser("export", help="Export CSV and JSON"); _common(p)
    p.add_argument("--run", type=int)
    p.add_argument("--out", default="exports")

    p = sub.add_parser("map", help="Build the content map (clusters, links, cannibalization)"); _common(p)
    p.add_argument("--run", type=int)
    p.add_argument("--out", default="exports")

    p = sub.add_parser("judge", help="Score LLM criteria and tag stage/intent (uses an API)"); _common(p)
    p.add_argument("--run", type=int)
    p.add_argument("--limit", type=int, help="Judge at most N articles not judged yet")
    p.add_argument("--provider", default="gemini")
    p.add_argument("--models", help="Comma-separated model list, first is preferred")
    p.add_argument("--yes", action="store_true", help="Run without stopping at the estimate")

    p = sub.add_parser("name-clusters", help="Give clusters readable names (one API call)"); _common(p)
    p.add_argument("--run", type=int)
    p.add_argument("--provider", default="gemini")
    p.add_argument("--models")

    p = sub.add_parser("validation-sheet", help="Excel sheet for manual scoring"); _common(p)
    p.add_argument("--run", type=int)
    p.add_argument("--n", type=int, default=10)
    p.add_argument("--out", default="validation/manual_scores.xlsx")

    p = sub.add_parser("compare", help="Agreement between manual and tool scores"); _common(p)
    p.add_argument("--run", type=int)
    p.add_argument("--sheet", default="validation/manual_scores.xlsx")

    p = sub.add_parser("topics", help="List the topics of a run"); _common(p)
    p.add_argument("--run", type=int)

    p = sub.add_parser("ai-audit", help="AI Overview audit for one topic (uses a SERP API)"); _common(p)
    p.add_argument("--run", type=int)
    p.add_argument("--topic", required=True, help="Topic id or part of its name")
    p.add_argument("--budget", type=int, default=40, help="Max searches to spend")
    p.add_argument("--brand", default="brand.yaml")
    p.add_argument("--queries", help="Reviewed query sheet (from plan-queries): only rows marked in 'use' are searched")
    p.add_argument("--refresh", action="store_true", help="Search again even if cached, for today's AI Overviews")
    p.add_argument("--yes", action="store_true")

    p = sub.add_parser("plan-queries", help="Write the searches to review before an AI Overview audit"); _common(p)
    p.add_argument("--run", type=int)
    p.add_argument("--topic", required=True, help="Topic id or part of its name")
    p.add_argument("--seeds", type=int, default=0,
                   help="Search this many proposals now to collect Google's own suggestions (costs searches)")
    p.add_argument("--brand", default="brand.yaml")
    p.add_argument("--out", help="CSV to write (default: queries/<topic>.csv)")

    p = sub.add_parser("brand-check", help="Visibility competitors for the brand name (uses a SERP API)"); _common(p)
    p.add_argument("--run", type=int)
    p.add_argument("--budget", type=int, default=20)
    p.add_argument("--brand", default="brand.yaml")
    p.add_argument("--yes", action="store_true")

    p = sub.add_parser("serve", help="Open the web interface"); _common(p)
    p.add_argument("--port", type=int, default=8777)
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--out", default="exports")

    p = sub.add_parser("build-demo", help="Static demo of the interface for one run"); _common(p)
    p.add_argument("--run", type=int)
    p.add_argument("--out", default="demo")
    p.add_argument("--full-texts", action="store_true", help="Include full article texts (private use only)")
    p.add_argument("--analytics", help="Google Tag Manager id (GTM-...): visit statistics, asked for with a consent banner")

    p = sub.add_parser("runs", help="List runs"); _common(p)

    args = parser.parse_args(argv)
    store = Store(args.db)

    if args.cmd == "serve":
        from .server import serve
        serve(db=args.db, principles_path=args.principles, out_dir=args.out, port=args.port,
              open_browser=not args.no_browser)
        return 0

    if args.cmd == "runs":
        for r in store.runs():
            print(f"{r['id']:>3}  {r['created_at']}  {r['n']:>4} articles  {r['label'] or ''}  {r['source']}")
        return 0

    principles = load_principles(args.principles)

    if args.cmd in ("crawl", "audit"):
        crawler = WebCrawler(site=args.site, include=args.include, sitemap=args.sitemap,
                             lang=args.lang, limit=args.limit, delay=args.delay,
                             exclude=args.exclude, refresh=args.refresh)
        print(f"Crawling {args.site}{args.include} ...")
        run_id = ingest(store, crawler, lang=args.lang, keep_news=args.keep_news, label=args.label)
        if args.cmd == "crawl":
            return 0
        check(store, run_id, principles)
        build_content_map(store, run_id, principles, args.db)
        for path in export(store, run_id, principles, Path(args.out)) + export_map(store, run_id, Path(args.out)):
            print(f"Wrote {path}")
        return 0

    if args.cmd == "ingest":
        folder = LocalFolder(Path(args.folder), base_url=args.base_url)
        ingest(store, folder, lang=args.lang, keep_news=True, label=args.label)
        return 0

    run_id = args.run or store.latest_run()
    if run_id is None:
        print("No runs yet. Use crawl or ingest first.")
        return 1
    if args.cmd == "check":
        check(store, run_id, principles)
        print(f"Checked run {run_id}")
    elif args.cmd == "judge":
        from .judge import render
        from .llm import get_provider
        done = store.judgments(run_id)
        todo = [a for a in store.articles(run_id) if a.id not in done][: args.limit or None]
        est = sum(len(render(a)) // 4 + 900 for a in todo)
        print(f"{len(todo)} article(s) to judge, about {est:,} input tokens "
              f"({len(done)} already judged and cached).")
        if not args.yes:
            print("Estimate only. Re-run with --yes to call the API.")
            return 0
        models = args.models.split(",") if args.models else None
        provider = get_provider(args.provider, args.db, models)
        judge(store, run_id, principles, provider, limit=args.limit)
        judge_all_titles(store, run_id, principles, provider)
        check(store, run_id, principles)
        u = provider.usage
        print(f"Done: {u.requests} API call(s), {u.cached} from cache, {u.input_tokens:,} input and "
              f"{u.output_tokens:,} output tokens. Models: {u.models}")
    elif args.cmd == "name-clusters":
        from .llm import get_provider
        provider = get_provider(args.provider, args.db, args.models.split(",") if args.models else None)
        print(f"Named {name_map_clusters(store, run_id, provider)} clusters")
    elif args.cmd == "topics":
        data = store.get_map(run_id) or {"clusters": []}
        for c in data["clusters"]:
            if c["size"] > 1:
                print(f"{c['id']:>3}  {c['size']:>2} articles  {c.get('name') or c['label']}")
    elif args.cmd == "plan-queries":
        from .aiaudit import load_brand, query_candidates, write_query_sheet
        from .llm import get_provider
        from .serp import SerpApi
        brand = load_brand(args.brand)
        data = store.get_map(run_id) or {"clusters": []}
        topic = _find_topic(data, args.topic)
        if topic is None:
            print("Topic not found. Use `answermap topics` to list them.")
            return 1
        serp = SerpApi(db_path=args.db, gl=brand.gl, hl=brand.hl, budget=args.seeds)
        rows = query_candidates(store=store, run_id=run_id, topic=topic, provider=get_provider("gemini", args.db),
                                serp=serp, seeds=args.seeds)
        name = re.sub(r"[^a-z0-9]+", "-", (topic.get("name") or topic["label"]).lower()).strip("-")
        out = Path(args.out or f"queries/{name}.csv")
        write_query_sheet(rows, out)
        marked = sum(1 for r in rows if r["use"])
        print(f"{len(rows)} searches written to {out}: {marked} AI proposals marked 'x', "
              f"{len(rows) - marked} suggestions from Google to consider. Searches used: {serp.used}.\n"
              f"Open it in Excel, keep an 'x' in the 'use' column only for searches people really type, then run\n"
              f"  answermap ai-audit --topic {topic['id']} --queries {out} --budget N")
    elif args.cmd in ("ai-audit", "brand-check"):
        from .aiaudit import audit_topic, brand_check, load_brand, read_query_sheet
        from .llm import get_provider
        from .serp import SerpApi
        brand = load_brand(args.brand)
        serp = SerpApi(db_path=args.db, gl=brand.gl, hl=brand.hl, budget=args.budget)
        left = serp.searches_left()
        reviewed = None
        if args.cmd == "ai-audit":
            data = store.get_map(run_id) or {"clusters": []}
            topic = _find_topic(data, args.topic)
            if topic is None:
                print("Topic not found. Use `answermap topics` to list them.")
                return 1
            if args.queries:
                reviewed = read_query_sheet(args.queries)
                plan = f"Topic '{topic.get('name') or topic['label']}': {len(reviewed)} reviewed queries from {args.queries}"
            else:
                plan = f"Topic '{topic.get('name') or topic['label']}': {topic['size']} articles, about {topic['size'] * 3} queries"
            if args.refresh:
                plan += ", searched again even if cached"
        else:
            plan = f"Brand check for {brand.ambiguity_names}: {1 + len(brand.qualifiers)} queries per name"
        print(f"{plan}. Budget {args.budget} searches (an AI Overview usually costs 2). "
              f"Searches left on the account: {left}. Cached searches are free.")
        if not args.yes:
            print("Plan only. Re-run with --yes to search.")
            return 0
        provider = get_provider("gemini", args.db)
        if args.cmd == "ai-audit":
            audit = audit_topic(store=store, run_id=run_id, topic=topic, provider=provider, serp=serp, brand=brand,
                                queries=reviewed, refresh=args.refresh)
            check(store, run_id, principles, brand_path=args.brand)
            s = audit["summary"]
            print(f"Done: {s['queries']} queries, {s['with_ai_overview']} with AI Overview, brand cited in "
                  f"{s['brand_cited']}, brand in top 10 for {s['brand_in_top10']}. Searches used {serp.used}, cached {serp.cached}.")
        else:
            res = brand_check(store=store, run_id=run_id, provider=provider, serp=serp, brand=brand)
            print(f"Done. Searches used {serp.used}, cached {serp.cached}. Visibility competitors: {res['visibility_competitors']}")
    elif args.cmd == "build-demo":
        from .server import build_demo
        print(f"Demo written to {build_demo(store, run_id, principles, Path(args.out), args.full_texts, args.analytics)}")
    elif args.cmd == "validation-sheet":
        from .validation import make_sheet
        print(f"Wrote {make_sheet(store, run_id, principles, Path(args.out), args.n)}")
    elif args.cmd == "compare":
        from .validation import compare
        res = compare(store, run_id, principles, Path(args.sheet))
        print(f"Overall agreement: {res['overall_agreement']} over {res['pairs']} scores")
        for cid, v in res["per_criterion"].items():
            print(f"  {cid:22} {v['agreement']}  (exact {v['exact']}/{v['n']}, within one {v['within_one']})")
    elif args.cmd == "map":
        data = build_content_map(store, run_id, principles, args.db)
        print(f"Run {run_id}: {len([c for c in data['clusters'] if c['size'] > 1])} clusters, "
              f"{len(data['suggestions'])} link suggestions, {len(data['cannibalization'])} cannibalization pairs")
        for path in export_map(store, run_id, Path(args.out)):
            print(f"Wrote {path}")
    elif args.cmd == "export":
        for path in export(store, run_id, principles, Path(args.out)) + export_map(store, run_id, Path(args.out)):
            print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
