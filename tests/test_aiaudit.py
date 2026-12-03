from answermap.aiaudit import BrandProfile, Competitor, audit_topic, brand_check, rule_label
from answermap.llm import Usage
from answermap.parse import parse_markdown
from answermap.serp import parse_ai_overview
from answermap.storage import Store

BRAND = BrandProfile(name="Acme", full_name="Acme Robots", domains=["acme.com"], products=["Acme1"],
                     competitors=[Competitor("Rival", ["rival.com"], ["RivalBot"])],
                     ambiguity_names=["Acme"], qualifiers=["robot"])


def test_rule_labels():
    assert rule_label("acme.com", BRAND) == ("Brand", None)
    assert rule_label("blog.acme.com", BRAND) == ("Brand", None)
    assert rule_label("rival.com", BRAND) == ("Competitor", "Rival")
    assert rule_label("reddit.com", BRAND)[0] == "UGC"
    assert rule_label("youtube.com", BRAND)[0] == "Creator"
    assert rule_label("osha.gov", BRAND)[0] == "Official"
    assert rule_label("unknown-vendor.com", BRAND) == (None, None)


def test_parse_ai_overview_drops_google_links():
    aio = parse_ai_overview({
        "text_blocks": [{"type": "paragraph", "snippet": "[Highlight start]AMRs navigate freely[Highlight end]"},
                        {"type": "list", "list": [{"snippet": "RivalBot is one option"}]}],
        "references": [{"index": 0, "link": "https://www.rival.com/x", "title": "x"},
                       {"index": 1, "link": "https://www.google.com/search?q=x", "title": "g"}]})
    assert aio["text"] == "AMRs navigate freely\n- RivalBot is one option"
    assert [r["domain"] for r in aio["references"]] == ["rival.com"]


class FakeSerp:
    used = 0
    cached = 0

    def search(self, q):
        refs = [{"index": 0, "link": "https://rival.com/a", "title": "Rival"},
                {"index": 1, "link": "https://acme.com/blog/a", "title": "Acme"}] if "amr" in q else \
               [{"index": 0, "link": "https://rival.com/b", "title": "Rival"}]
        return {"query": q, "ai_overview": {"present": True, "loaded": True,
                                            "text": "RivalBot and Acme1 are options.", "references":
                                            [{**r, "domain": r["link"].split("/")[2], "source": ""} for r in refs]},
                "organic": [{"position": 1, "title": "Acme", "link": "https://acme.com/blog/a", "domain": "acme.com",
                             "source": "", "snippet": ""}],
                "related_questions": []}


class FakeLLM:
    name = "fake"

    def __init__(self):
        self.usage = Usage()

    def json(self, system, user, schema, *, tag=""):
        if tag.startswith("queries"):
            aid = user.split("id: ")[1].split("\n")[0]
            return {"articles": [{"id": aid, "queries": ["amr basics", "what is an amr"],
                                  "alternative": "mobile robot basics"}]}, "fake"
        if tag.startswith("mentions"):
            return {"answers": []}, "fake"
        if tag.startswith("coverage"):
            return {"subtopics": [{"subtopic": "navigation", "status": "covered", "note": ""},
                                  {"subtopic": "pricing", "status": "missing", "note": "no prices"}]}, "fake"
        if tag.startswith("ambiguity"):
            about = "robot" in user.split("SEARCH: ")[1].split("\n")[0]
            return {"results": [{"n": 0, "about_company": about, "meaning": "" if about else "cartoon company"}],
                    "ai_overview_relation": "main_topic" if about else "absent",
                    "ai_overview_meaning": "x"}, "fake"
        return {"domains": []}, "fake"


def _store(tmp_path):
    store = Store(str(tmp_path / "t.db"))
    run = store.new_run({"connector": "test"})
    a = parse_markdown("---\nurl: https://acme.com/blog/a\n---\n# AMR basics\n\n" + "Text. " * 80, location="a.md")
    store.add_article(run, a)
    store.commit()
    return store, run, a


def test_audit_topic_end_to_end(tmp_path):
    store, run, a = _store(tmp_path)
    topic = {"id": 0, "name": "AMR", "members": [a.id]}
    audit = audit_topic(store=store, run_id=run, topic=topic, provider=FakeLLM(), serp=FakeSerp(),
                        brand=BRAND, log=lambda *_: None)
    s = audit["summary"]
    assert s["queries"] == 3 and s["with_ai_overview"] == 3
    assert s["brand_cited"] == 2                      # the two "amr" queries cite acme.com
    assert s["competitors_cited"] == {"Rival": 3}
    first = audit["results"][0]
    assert first["competitors_named"] == ["RivalBot"] and first["brand_named_in_text"]
    assert audit["coverage"][a.id]["score"] == 1      # 1 of 2 subtopics covered
    # main query cites rival.com + acme.com, the variant only rival.com
    assert audit["stability"][0]["source_overlap"] == 0.5
    assert audit["stability"][0]["brand_cited"] == [True, False]
    assert store.get_audit(run, "topic:0")["summary"]["queries"] == 3


def test_brand_check_ranks_qualifiers(tmp_path):
    store, run, _ = _store(tmp_path)

    class Serp(FakeSerp):
        def search(self, q):
            r = super().search(q)
            r["organic"] = [{"position": 1, "title": "x", "link": "https://other.com", "domain": "other.com",
                             "source": "", "snippet": ""}]
            return r

    data = brand_check(store=store, run_id=run, provider=FakeLLM(), serp=Serp(), brand=BRAND, log=lambda *_: None)
    assert data["baseline"][0]["brand_share"] == 0
    assert data["qualifier_ranking"][0]["query"] == "Acme robot"
    assert data["visibility_competitors"] == {"cartoon company": 1}
