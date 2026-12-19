"""Local web interface: a small server on 127.0.0.1 that serves the UI and runs analyses.

Only standard library. The same front-end also works as a static demo (it reads
data.json when no server answers), see `build_demo`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .aiaudit import BrandProfile, Competitor, audit_topic, brand_check, load_brand
from .connectors import LocalFolder, WebCrawler
from .llm import get_provider, load_env
from .pipeline import (build_content_map, check, export, export_map, ingest, judge, judge_all_titles,
                       name_map_clusters, run_bundle)
from .principles import load_principles
from .serp import SerpApi
from .storage import Store

WEB_DIR = Path(__file__).resolve().parent / "web"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
         ".svg": "image/svg+xml"}


class Job:
    """One analysis at a time, running in a background thread."""

    def __init__(self):
        self.state = "idle"
        self.log: list[str] = []
        self.run_id: int | None = None
        self.lock = threading.Lock()

    def write(self, line: str):
        self.log.append(str(line))

    def to_dict(self):
        return {"state": self.state, "log": self.log[-200:], "run_id": self.run_id}


def set_env_key(name: str, value: str, path: Path = Path(".env")) -> None:
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    lines = [l for l in lines if not l.startswith(name + "=")] + [f"{name}={value}"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ[name] = value


def clean_weights(w) -> dict[str, float]:
    """Weights from the interface: criterion id -> 0 (off) to 3."""
    out = {}
    for k, v in (w or {}).items():
        try:
            out[str(k)] = max(0.0, min(3.0, float(v)))
        except (TypeError, ValueError):
            continue
    return out


class App:
    def __init__(self, db: str, principles_path: str, out_dir: str, brand_path: str = "brand.yaml"):
        self.db, self.principles_path, self.out_dir, self.brand_path = db, principles_path, out_dir, brand_path
        self.job = Job()
        self._serp_left: tuple[int | None, float] = (None, 0.0)

    def principles(self):
        return load_principles(self.principles_path)

    def brand_defaults(self) -> dict:
        if not Path(self.brand_path).exists():
            return {}
        b = load_brand(self.brand_path)
        return {"name": b.name, "competitors": [c.name for c in b.competitors], "gl": b.gl, "hl": b.hl,
                "domains": b.domains, "brand_searches": len(b.ambiguity_names or [b.name]) * (1 + len(b.qualifiers))}

    def searches_left(self, refresh: bool = False) -> int | None:
        """SerpApi credits left this month; asks SerpApi only on refresh, at most every 10 minutes."""
        if not os.environ.get("SERPAPI_API_KEY"):
            return None
        now = time.time()
        if refresh and self._serp_left[1] < now - 600:
            try:
                self._serp_left = (SerpApi(db_path=self.db).searches_left(), now)
            except Exception:
                self._serp_left = (None, now)
        return self._serp_left[0]

    def status(self) -> dict:
        load_env()
        store = Store(self.db)
        runs = []
        for r in store.runs():
            src = json.loads(r["source"])
            runs.append({"id": r["id"], "created_at": r["created_at"], "label": r["label"], "articles": r["n"],
                         "source": src.get("site") or src.get("folder") or "",
                         "has_map": store.get_map(r["id"]) is not None})
        return {"runs": runs, "has_gemini_key": bool(os.environ.get("GEMINI_API_KEY")),
                "has_serp_key": bool(os.environ.get("SERPAPI_API_KEY")),
                "searches_left": self.searches_left(), "brand": self.brand_defaults(),
                "criteria": [{"id": c.id, "name": c.name, "description": c.description, "needs": c.needs,
                              "default_weight": float(c.weights.get("default", 1.0))} for c in self.principles().criteria],
                "job": self.job.to_dict()}

    def brand_for(self, p: dict) -> BrandProfile:
        """brand.yaml when the brand name matches it, else a minimal profile from the form."""
        name = (p.get("brand") or "").strip()
        base = load_brand(self.brand_path) if Path(self.brand_path).exists() else BrandProfile(name=name)
        if name and name.lower() != base.name.lower():
            site = urlparse(p["site"] if "://" in (p.get("site") or "") else "https://" + (p.get("site") or "")).netloc
            base = BrandProfile(name=name, domains=[site.removeprefix("www.")] if site else [],
                                ambiguity_names=[name], gl=base.gl, hl=base.hl)
        names = [c.strip() for c in (p.get("competitors") or "").split(",") if c.strip()]
        if names:
            known = {c.name.lower(): c for c in base.competitors}
            base.competitors = [known.get(n.lower()) or Competitor(n) for n in names]
        if p.get("gl"):
            base.gl = p["gl"]
        if p.get("hl"):
            base.hl = p["hl"]
        return base

    def start(self, params: dict) -> dict:
        with self.job.lock:
            if self.job.state == "running":
                return {"error": "An analysis is already running"}
            self.job = Job()
            self.job.state = "running"
        threading.Thread(target=self._run, args=(params,), daemon=True).start()
        return {"ok": True}

    def _run(self, p: dict):
        job, log = self.job, self.job.write
        try:
            store = Store(self.db)
            principles = self.principles()
            if p.get("folder"):
                connector = LocalFolder(Path(p["folder"]))
                log(f"Reading folder {p['folder']}")
                run_id = ingest(store, connector, lang=p.get("lang") or None, keep_news=True,
                                label=p.get("label"), log=log)
            else:
                site = p["site"].strip()
                parsed = urlparse(site if "://" in site else "https://" + site)
                root = f"{parsed.scheme}://{parsed.netloc}"
                include = p.get("include") or (parsed.path if parsed.path not in ("", "/") else "/blog/")
                include = "/" + include.strip("/") + "/"
                log(f"Finding articles on {root}{include}")
                since = (p.get("since") or "").strip()[:10] or None
                if since:
                    log(f"Only articles published on or after {since}")
                crawler = WebCrawler(site=root, include=include, lang=p.get("lang") or "en",
                                     limit=int(p["limit"]) if p.get("limit") else None, since=since)
                run_id = ingest(store, crawler, lang=p.get("lang") or "en", label=p.get("label"), log=log)
            job.run_id = run_id
            want_map = p.get("map", True) or p.get("ai_topics")
            store.save_audit(run_id, "settings", {
                "brand": (p.get("brand") or "").strip(), "weights": clean_weights(p.get("weights")),
                "parts": {"judge": bool(p.get("judge")), "map": bool(want_map),
                          "ai_topics": int(p.get("ai_topics") or 0), "brand_check": bool(p.get("brand_check"))}})
            log("Running the automatic checks")
            check(store, run_id, principles)
            if want_map:
                log("Grouping the articles into topics")
                build_content_map(store, run_id, principles, self.db)
            provider = None
            if p.get("judge") or p.get("ai_topics") or p.get("brand_check"):
                provider = get_provider("gemini", self.db)
            if p.get("judge"):
                log("Asking the AI to read each article (this takes a few minutes)")
                judge(store, run_id, principles, provider, log=log)
                log("Reviewing the titles")
                judge_all_titles(store, run_id, principles, provider)
                if want_map:
                    log("Naming the topics")
                    build_content_map(store, run_id, principles, self.db)
                    name_map_clusters(store, run_id, provider)
                check(store, run_id, principles)
            if p.get("ai_topics") or p.get("brand_check"):
                brand = self.brand_for(p)
                brand_searches = len(brand.ambiguity_names or [brand.name]) * (1 + len(brand.qualifiers))
                budget = int(p.get("ai_topics") or 0) * 14 + (brand_searches if p.get("brand_check") else 0)
                serp = SerpApi(db_path=self.db, gl=brand.gl, hl=brand.hl, budget=budget)
                if p.get("ai_topics"):
                    cmap = store.get_map(run_id) or {"clusters": []}
                    chosen = sorted([c for c in cmap["clusters"] if c["size"] > 1], key=lambda c: -c["size"])
                    for topic in chosen[:int(p["ai_topics"])]:
                        log(f"Asking Google about the topic \"{topic.get('name') or topic['label']}\"")
                        audit_topic(store=store, run_id=run_id, topic=topic, provider=provider, serp=serp,
                                    brand=brand, log=log)
                    check(store, run_id, principles)
                if p.get("brand_check"):
                    log(f"Checking what the name \"{brand.name}\" means on Google")
                    brand_check(store=store, run_id=run_id, provider=provider, serp=serp, brand=brand, log=log)
                log(f"Searches used: {serp.used} ({serp.cached} from cache)")
                self._serp_left = (None, 0.0)
            if provider:
                u = provider.usage
                log(f"AI calls: {u.requests} ({u.cached} from cache)")
            export(store, run_id, principles, Path(self.out_dir))
            if want_map:
                export_map(store, run_id, Path(self.out_dir))
            log("Done")
            job.state = "done"
        except Exception as e:  # report any failure in the UI
            log(f"ERROR: {e}")
            log(traceback.format_exc(limit=3))
            job.state = "error"


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep the console quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), TYPES[".json"])

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/api/status":
                return self._json(app.status())
            if path == "/api/searches":
                load_env()
                return self._json({"searches_left": app.searches_left(refresh=True)})
            if path == "/api/job":
                return self._json(app.job.to_dict())
            m = re.fullmatch(r"/api/run/(\d+)", path)
            if m:
                return self._json(run_bundle(Store(app.db), int(m.group(1)), app.principles()))
            name = "index.html" if path in ("/", "") else path.lstrip("/")
            target = (WEB_DIR / name).resolve()
            if WEB_DIR not in target.parents or not target.is_file():
                return self._send(404, b"Not found", "text/plain")
            self._send(200, target.read_bytes(), TYPES.get(target.suffix, "application/octet-stream"))

        def do_POST(self):
            path = urlparse(self.path).path
            body = self._body()
            if path == "/api/analyze":
                if not body.get("site") and not body.get("folder"):
                    return self._json({"error": "Give a blog address or a folder"}, 400)
                return self._json(app.start(body))
            m = re.fullmatch(r"/api/run/(\d+)/weights", path)
            if m:
                run_id, store = int(m.group(1)), Store(app.db)
                settings = store.audits(run_id).get("settings") or {}
                settings["weights"] = clean_weights(body.get("weights"))
                store.save_audit(run_id, "settings", settings)
                check(store, run_id, app.principles())
                return self._json({"ok": True})
            if path == "/api/settings":
                for field, env in (("gemini_api_key", "GEMINI_API_KEY"), ("serpapi_api_key", "SERPAPI_API_KEY")):
                    key = (body.get(field) or "").strip()
                    if key:
                        set_env_key(env, key)
                return self._json({"ok": True})
            self._send(404, b"Not found", "text/plain")

    return Handler


def serve(db: str = "data/answermap.db", principles_path: str = "principles.yaml", out_dir: str = "exports",
          port: int = 8777, open_browser: bool = True):
    app = App(db, principles_path, out_dir)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
    url = f"http://127.0.0.1:{port}/"
    print(f"AnswerMap is running at {url}  (close this window to stop it)")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


def build_demo(store: Store, run_id: int, principles, out: Path, full_texts: bool = False,
               analytics: str | None = None) -> Path:
    """Static copy of the interface with one run's data: can be hosted anywhere.

    `analytics`: a Google Tag Manager id (GTM-...); adds visit statistics behind a consent banner.

    The full article texts are left out by default: a public demo should show the
    overlapping passages, not republish other companies' articles."""
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(WEB_DIR, out)
    bundle = run_bundle(store, run_id, principles)
    if not full_texts:
        bundle["texts"] = {}
        bundle["public_demo"] = True
    (out / "data.json").write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    if analytics:
        if not re.fullmatch(r"GTM-[A-Z0-9]+", analytics):
            raise ValueError(f"not a Tag Manager id: {analytics}")
        page = out / "index.html"
        html = page.read_text(encoding="utf-8")
        page.write_text(html.replace("</body>", f'<script src="analytics.js" data-id="{analytics}"></script>\n</body>'),
                        encoding="utf-8")
    else:
        (out / "analytics.js").unlink(missing_ok=True)
    _version_assets(out)
    return out


def _version_assets(out: Path) -> None:
    """Add ?v=<content hash> to the demo's own files. Hosts such as GitHub Pages let browsers keep
    files for a while: without this, a visitor can get the new page with the old styles."""
    def tag(name: str) -> str:
        return f"{name}?v={hashlib.sha1((out / name).read_bytes()).hexdigest()[:10]}"

    app = out / "app.js"                       # first the data, since it changes app.js itself
    app.write_text(app.read_text(encoding="utf-8").replace('fetch("data.json")', f'fetch("{tag("data.json")}")'),
                   encoding="utf-8")
    page = out / "index.html"
    html = page.read_text(encoding="utf-8")
    for name in ("app.css", "map.js", "app.js", "analytics.js"):
        if (out / name).exists():
            html = html.replace(f'"{name}"', f'"{tag(name)}"')
    page.write_text(html, encoding="utf-8")
