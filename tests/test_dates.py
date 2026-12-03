from answermap.connectors import WebCrawler
from answermap.parse import parse_html

PAGE = """<html><head>{head}</head><body><main><h1>T</h1><p>{text}</p></main></body></html>"""
TEXT = "Some useful text about the subject. " * 20


def test_published_date_from_schema_meta_or_time():
    ld = '<script type="application/ld+json">{"@type":"BlogPosting","datePublished":"2021-03-04T10:00:00Z"}</script>'
    assert parse_html(PAGE.format(head=ld, text=TEXT), location="a").published == "2021-03-04"
    meta = '<meta property="article:published_time" content="2023-05-06">'
    assert parse_html(PAGE.format(head=meta, text=TEXT), location="b").published == "2023-05-06"
    assert parse_html(PAGE.format(head="", text=TEXT), location="c").published is None


class FakeCrawler(WebCrawler):
    """No network: candidates come from a fixed list, pages from a dict."""
    pages: dict = {}
    urls: list = []

    def _load_robots(self):
        pass

    def _sitemap_roots(self):
        return []

    def _read_index_page(self):
        return list(self.urls)

    def _cached(self, url):
        return self.pages.get(url)


def test_limit_keeps_newest_and_since_skips_old():
    base = "https://ex.com/blog/"
    FakeCrawler.urls = [(base + "old", "2020-01-01"), (base + "new", "2026-10-01"), (base + "mid", "2025-01-01"),
                        (base + "republished", "2026-11-01")]
    date = lambda d: f'<meta property="article:published_time" content="{d}">'
    FakeCrawler.pages = {base + "old": PAGE.format(head=date("2019-05-01"), text=TEXT),
                         base + "new": PAGE.format(head=date("2026-09-30"), text=TEXT),
                         base + "mid": PAGE.format(head=date("2024-12-01"), text=TEXT),
                         base + "republished": PAGE.format(head=date("2018-01-01"), text=TEXT)}
    c = FakeCrawler(site="https://ex.com", include="/blog/", limit=2)
    assert [u.rsplit("/", 1)[-1] for u, _ in c.discover()] == ["republished", "new"]
    c = FakeCrawler(site="https://ex.com", include="/blog/", since="2024-06-01", limit=5)
    got = [a.location.rsplit("/", 1)[-1] for a in c.articles()]
    # "old" is skipped from the sitemap date, "republished" from its page date
    assert got == ["new", "mid"]
    assert any("published before" in l for l in c.log) and any("last changed before" in l for l in c.log)
