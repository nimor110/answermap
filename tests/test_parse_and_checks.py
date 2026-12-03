from pathlib import Path

import docx
import pytest

from answermap.checks import Context, norm_url, run_checks, summarize
from answermap.connectors import LocalFolder
from answermap.parse import parse_html, parse_markdown
from answermap.principles import load_principles

ROOT = Path(__file__).resolve().parents[1]

PAGE = """
<html lang="en"><head>
<link rel="canonical" href="https://example.com/blog/agv-vs-amr">
<meta name="description" content="AGV or AMR?">
<script type="application/ld+json">
{"@context":"https://schema.org","@graph":[{"@type":"Article","headline":"x"},
 {"@type":"FAQPage","mainEntity":[{"@type":"Question","name":"Is it safe?",
   "acceptedAnswer":{"@type":"Answer","text":"Yes."}}]}]}
</script></head>
<body>
<header><nav><a href="/">Home</a><a href="/blog/other">Menu link</a></nav></header>
<main>
  <h1>AGV vs AMR: what is the difference?</h1>
  <h2>Key takeaways</h2>
  <ul><li>AMRs navigate freely.</li><li>AGVs follow fixed paths.</li></ul>
  <div class="rich-text">Text sitting directly in a div is still captured.</div>
  <h2>What is an AMR?</h2>
  <p>An AMR is a mobile robot. Adoption grew 35% in 2024 according to the IFR report.</p>
  <p>Costs fell by 20% last year.</p>
  <h2>Comparison</h2>
  <table><tr><th>Feature</th><th>AMR</th><th>AGV</th></tr><tr><td>Path</td><td>Free</td><td>Fixed</td></tr></table>
  <p>See also <a href="/blog/amr-safety">AMR safety</a> and <a href="https://example.com/blog/roi">ROI</a>.</p>
  <h2>FAQ</h2>
  <h3>Is an AMR safe?</h3><p>Yes, with a risk assessment.</p>
  <h3>How much does it cost?</h3><p>It depends on payload.</p>
  <h3>Can it use elevators?</h3><p>Yes, with integration.</p>
  <h2>Related articles</h2>
  <p><a href="/blog/x">Widget link that must be ignored</a></p>
</main>
<footer><a href="/privacy">Privacy</a></footer>
</body></html>
"""


@pytest.fixture(scope="module")
def principles():
    return load_principles(ROOT / "principles.yaml")


@pytest.fixture(scope="module")
def article():
    return parse_html(PAGE, location="test", base_url="https://example.com/blog/agv-vs-amr")


def test_parse_structure(article):
    assert article.title == "AGV vs AMR: what is the difference?"
    assert article.url == "https://example.com/blog/agv-vs-amr"
    assert article.lang == "en"
    kinds = [b.kind for b in article.blocks]
    assert "table" in kinds and "list" in kinds
    texts = [b.text for b in article.blocks]
    assert "Text sitting directly in a div is still captured." in texts
    # nav, footer and the "Related articles" widget are dropped
    assert not any("Menu link" in t or "Privacy" in t or "Widget link" in t for t in texts)
    assert "Related articles" not in [h.text for h in article.headings]
    assert {"Article", "FAQPage"} <= set(article.schema_types)


def scores(article, principles, corpus=()):
    ctx = Context(corpus_urls={norm_url(u) for u in corpus})
    return {r.criterion: r for r in run_checks(article, principles, ctx)}


def test_checks(article, principles):
    corpus = ["https://example.com/blog/agv-vs-amr", "https://example.com/blog/amr-safety",
              "https://example.com/blog/roi"]
    r = scores(article, principles, corpus)
    assert r["key_takeaways"].score == 2
    assert r["question_headings"].score == 1          # 1 of 4 H2s is a question (25%)
    assert r["faq_section"].score == 2
    assert r["faq_section"].details["questions"] == 3
    assert r["structured_data"].score == 2
    assert r["comparison_tables"].score == 2
    assert r["internal_links"].score == 1              # 2 links inside the set
    assert r["sourced_statistics"].score == 2          # 1 of 2 attributed = 50%
    assert r["neutrality"].status == "pending_llm"
    assert r["query_match"].status == "missing_data"
    s = summarize(article, list(r.values()), principles)
    assert 0 <= s["score_pct"] <= 100
    assert len(s["top_fixes"]) <= 3


def test_placeholders_score_zero(principles):
    a = parse_markdown("# Title\n\nAMRs cut costs by [STATS NEEDED] in most plants. " + "word " * 60,
                       location="x.md")
    assert scores(a, principles)["sourced_statistics"].score == 0


def test_markdown_front_matter(principles):
    md = "---\nurl: https://example.com/blog/a\nrole: pillar\ncluster: safety\n---\n# A\n\nBody text."
    a = parse_markdown(md, location="a.md")
    assert a.url == "https://example.com/blog/a"
    assert a.tags == {"role": "pillar", "cluster": "safety"}
    assert scores(a, principles)["structured_data"].status == "not_applicable"


def test_local_folder_docx(tmp_path):
    cluster = tmp_path / "amr-safety"
    cluster.mkdir()
    d = docx.Document()
    d.add_heading("PILLAR guide to AMR safety", level=1)
    d.add_paragraph("Intro paragraph about safety.")
    d.add_heading("What standards apply?", level=2)
    d.add_paragraph("ISO 3691-4 applies.", style="List Bullet")
    d.add_paragraph("EN 1525 is older.", style="List Bullet")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Standard", "Scope"
    d.save(cluster / "PILLAR AMR safety.docx")
    (tmp_path / "urls.csv").write_text("file,url\nPILLAR AMR safety.docx,https://example.com/blog/safety\n",
                                       encoding="utf-8")

    [a] = list(LocalFolder(tmp_path).articles())
    assert a.tags == {"cluster": "amr-safety", "role": "pillar"}
    assert a.url == "https://example.com/blog/safety"
    assert [b.kind for b in a.blocks] == ["heading", "paragraph", "heading", "list", "table"]
    assert a.blocks[3].items == ["ISO 3691-4 applies.", "EN 1525 is older."]
