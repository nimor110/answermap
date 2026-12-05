"""The crawler follows robots.txt by name, its Crawl-delay, and slows down when asked."""
from answermap.connectors.crawler import WebCrawler


class Resp:
    def __init__(self, status, text="", headers=None):
        self.status_code, self.text, self.headers = status, text, headers or {}


def crawler(responses, tmp_path):
    c = WebCrawler(site="https://example.com", cache_dir=tmp_path, delay=0)
    seq = iter(responses)
    c.session.get = lambda url, timeout=30: next(seq)
    return c


def test_robots_rules_for_answermap_apply(tmp_path):
    c = crawler([Resp(200, "User-agent: AnswerMap\nDisallow: /blog/private\nCrawl-delay: 5\n")], tmp_path)
    c._load_robots()
    assert not c.allowed("https://example.com/blog/private/x")
    assert c.allowed("https://example.com/blog/public")
    assert c.delay == 5


def test_robots_refused_means_crawl_nothing(tmp_path):
    c = crawler([Resp(403)], tmp_path)
    c._load_robots()
    assert not c.allowed("https://example.com/blog/a")


def test_stops_when_site_keeps_asking_to_slow_down(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    c = crawler([Resp(429, headers={"Retry-After": "1"})] * 5, tmp_path)
    c.max_slowdowns = 2
    assert c._get("https://example.com/a") is None
    assert c._get("https://example.com/b") is None
    assert c.stopped and "slow down" in c.stopped
