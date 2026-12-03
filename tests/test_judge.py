from pathlib import Path

from answermap.checks import Context, apply_judgment, run_checks
from answermap.judge import build_request, clean, judge_article
from answermap.llm import Usage
from answermap.parse import parse_markdown
from answermap.principles import load_principles

ROOT = Path(__file__).resolve().parents[1]
P = load_principles(ROOT / "principles.yaml")
ARTICLE = parse_markdown(
    "# AMR safety\n\nAn AMR is a mobile robot that navigates on its own. " + "Safety matters. " * 30 +
    "\n\n## Is it safe?\n\nYes, with a risk assessment.", location="a.md")


class FakeProvider:
    name = "fake"

    def __init__(self, response):
        self.response = response
        self.usage = Usage()
        self.calls = []

    def json(self, system, user, schema, *, tag=""):
        self.calls.append((system, user, schema))
        return self.response, "fake-model"


RESPONSE = {
    "topic": "AMR safety — basics", "subtopics": ["risk"], "entities": ["AMR"],
    "stage": "awareness", "intent": "informational", "scope": "focused",
    "criteria": [
        {"id": "neutrality", "score": 2, "evidence": "An AMR is a mobile robot", "reason": "Factual."},
        {"id": "definitions_examples", "score": 5, "evidence": "a sentence that is not there", "reason": "x"},
        {"id": "not_a_criterion", "score": 1, "evidence": "", "reason": ""},
    ],
}


def test_request_lists_only_llm_criteria():
    user, schema = build_request(ARTICLE, P, {})
    ids = schema["properties"]["criteria"]["items"]["properties"]["id"]["enum"]
    assert "neutrality" in ids and "faq_section" in ids
    assert "question_headings" not in ids          # pure code criterion
    assert "ai_overview_coverage" not in ids       # needs SERP data
    assert "AMR safety" in user


def test_clean_validates_and_verifies_quotes():
    out = clean(RESPONSE, ARTICLE, P)
    assert out["topic"] == "AMR safety, basics"     # no em dashes
    assert set(out["criteria"]) == {"neutrality", "definitions_examples"}
    assert out["criteria"]["neutrality"]["quote_verified"] is True
    assert out["criteria"]["definitions_examples"]["quote_verified"] is False
    assert out["criteria"]["definitions_examples"]["score"] == 2   # clamped


def test_judgment_overrides_pending_and_flags_unverified_quotes():
    provider = FakeProvider(RESPONSE)
    j = judge_article(provider, ARTICLE, P, {})
    assert j["model"] == "fake-model"
    results = {r.criterion: r for r in apply_judgment(run_checks(ARTICLE, P, Context()), j)}
    assert results["neutrality"].status == "scored" and results["neutrality"].score == 2
    assert any("not found" in e for e in results["definitions_examples"].evidence)
    assert results["answer_first"].status == "pending_llm"     # not in the response
