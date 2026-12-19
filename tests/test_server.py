import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from answermap.pipeline import check, ingest, run_bundle
from answermap.principles import load_principles
from answermap.server import App, build_demo, make_handler, set_env_key
from answermap.storage import Store

ROOT = Path(__file__).resolve().parents[1]


class OneArticle:
    name = "test"
    log = []

    def describe(self):
        return {"connector": "test", "site": "https://ex.com"}

    def articles(self):
        from answermap.parse import parse_markdown
        a = parse_markdown("---\nurl: https://ex.com/blog/a\n---\n# A guide\n\n" + "Some useful text. " * 40,
                           location="a.md")
        yield a


def make_store(tmp_path):
    db = str(tmp_path / "t.db")
    store = Store(db)
    principles = load_principles(ROOT / "principles.yaml")
    run_id = ingest(store, OneArticle(), keep_news=True, log=lambda *_: None)
    check(store, run_id, principles)
    return db, store, principles, run_id


def test_bundle_and_demo(tmp_path):
    db, store, principles, run_id = make_store(tmp_path)
    bundle = run_bundle(store, run_id, principles)
    assert bundle["run"]["id"] == run_id
    assert bundle["articles"][0]["title"] == "A guide"
    assert {c["id"] for c in bundle["criteria"]} >= {"faq_section", "neutrality"}
    out = build_demo(store, run_id, principles, tmp_path / "demo")
    assert (out / "index.html").exists()
    assert json.loads((out / "data.json").read_text(encoding="utf-8"))["run"]["id"] == run_id
    assert not (out / "analytics.js").exists()          # no statistics unless asked for


def test_demo_files_are_versioned_and_analytics_is_opt_in(tmp_path):
    db, store, principles, run_id = make_store(tmp_path)
    out = build_demo(store, run_id, principles, tmp_path / "demo", analytics="GTM-TEST1")
    html = (out / "index.html").read_text(encoding="utf-8")
    for name in ("app.css", "map.js", "app.js", "analytics.js"):
        assert f'"{name}?v=' in html and f'"{name}"' not in html
    assert 'data-id="GTM-TEST1"' in html
    assert 'fetch("data.json?v=' in (out / "app.js").read_text(encoding="utf-8")


def test_api_and_static_files(tmp_path):
    db, store, principles, run_id = make_store(tmp_path)
    app = App(db, str(ROOT / "principles.yaml"), str(tmp_path / "exports"))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        status = json.load(urllib.request.urlopen(base + "/api/status"))
        assert status["runs"][0]["id"] == run_id
        run = json.load(urllib.request.urlopen(f"{base}/api/run/{run_id}"))
        assert run["articles"][0]["title"] == "A guide"
        assert b"AnswerMap" in urllib.request.urlopen(base + "/").read()
        try:
            urllib.request.urlopen(base + "/../pyproject.toml")
            assert False, "path traversal should be refused"
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        httpd.shutdown()


def test_brand_from_form(tmp_path):
    app = App(str(tmp_path / "t.db"), str(ROOT / "principles.yaml"), str(tmp_path), brand_path=str(ROOT / "brand.yaml"))
    same = app.brand_for({"brand": "MiR", "competitors": "KUKA, NewCo", "gl": "dk", "hl": "en"})
    assert [c.name for c in same.competitors] == ["KUKA", "NewCo"]
    assert same.competitors[0].domains and same.gl == "dk" and same.qualifiers
    other = app.brand_for({"brand": "Acme", "site": "https://www.acme.com/blog"})
    assert other.name == "Acme" and other.domains == ["acme.com"] and other.ambiguity_names == ["Acme"]


def test_custom_weights_switch_criteria_off(tmp_path):
    db, store, principles, run_id = make_store(tmp_path)
    before = store.summaries(run_id)
    aid = next(iter(before))
    store.save_audit(run_id, "settings", {"weights": {"faq_section": 0, "key_takeaways": 2}})
    check(store, run_id, principles)
    after = store.summaries(run_id)[aid]
    assert after["criteria_scored"] == before[aid]["criteria_scored"]
    assert all(f["criterion"] != "faq_section" for f in after["top_fixes"])
    crit = {c["id"]: c for c in run_bundle(store, run_id, principles)["criteria"]}
    assert crit["faq_section"]["weight"] == 0 and crit["key_takeaways"]["weight"] == 2
    assert crit["neutrality"]["weight"] == crit["neutrality"]["default_weight"]


def test_set_env_key_replaces_line(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# comment\nGEMINI_API_KEY=old\nOTHER=1\n", encoding="utf-8")
    set_env_key("GEMINI_API_KEY", "new", env)
    text = env.read_text(encoding="utf-8")
    assert "GEMINI_API_KEY=new" in text and "old" not in text and "OTHER=1" in text
