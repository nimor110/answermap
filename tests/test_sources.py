from pathlib import Path

from answermap.checks import Context, check_external_sources
from answermap.models import Article, Block, Link
from answermap.principles import load_principles

ROOT = Path(__file__).resolve().parents[1]


def article(links):
    return Article(source="web", location="https://www.brand.com/blog/a", url="https://www.brand.com/blog/a",
                   title="T", blocks=[Block(kind="paragraph", text="Some text.", links=links)])


def test_competitor_by_name():
    from answermap.aiaudit import BrandProfile, Competitor, competitor_by_name
    b = BrandProfile(name="Siteimprove", competitors=[Competitor("Semrush"), Competitor("Level Access")])
    assert competitor_by_name(b, "", "semrush.com") == "Semrush"
    assert competitor_by_name(b, "Level Access", "levelaccess.com") == "Level Access"
    assert competitor_by_name(b, "Some Agency", "agency.com") is None


def test_external_sources_counts_only_real_sources():
    c = load_principles(ROOT / "principles.yaml").get("external_sources")
    ctx = Context(own_domains={"brand.com", "sister.com"}, competitor_domains={"rival.com": "Rival"})
    links = [Link("https://www.brand.com/products", "own", internal=True),
             Link("https://shop.sister.com/x", "related site"),
             Link("https://www.linkedin.com/share?u=x", "share"),
             Link("https://rival.com/blog", "competitor"),
             Link("https://ifr.org/report", "IFR"),
             Link("https://www.iso.org/standard/1", "ISO"),
             Link("https://ifr.org/other", "IFR again"),
             Link("mailto:x@brand.com", "mail")]
    score, ev, details = check_external_sources(article(links), c, ctx)
    assert details["external_domains"] == ["ifr.org", "iso.org"]
    assert details["competitor_links"] == ["Rival"]
    assert score == 1 and "not counted" in ev[1]


def test_google_documentation_counts_but_google_search_does_not():
    c = load_principles(ROOT / "principles.yaml").get("external_sources")
    links = [Link("https://www.google.com/search?q=x", "search"),
             Link("https://maps.google.com/?q=odense", "map"),
             Link("https://support.google.com/google-ads/answer/1", "Google Ads help"),
             Link("https://developers.google.com/search/docs", "Search Central")]
    _, _, details = check_external_sources(article(links), c, Context())
    assert details["external_domains"] == ["developers.google.com", "support.google.com"]
