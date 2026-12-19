"""Site builders that confused the parser: post classes like 'author-jane', icon H1s, a thin <main>."""
from answermap.parse import parse_html

PARA = "<p>" + " ".join(["word"] * 120) + "</p>"


def test_post_container_with_author_class_is_kept():
    html = f"""<html><head><title>How we test agents | Site</title></head><body>
      <article class="h-entry author-jane-doe category-social"><h1>How we test agents</h1>{PARA * 4}</article>
      <div class="author-box"><p>Jane writes about data.</p></div></body></html>"""
    a = parse_html(html, location="https://x.com/blog/a")
    words = sum(b.word_count for b in a.blocks)
    assert words >= 480 and "Jane writes" not in " ".join(b.text for b in a.blocks)


def test_icon_h1_is_not_the_title():
    html = f"""<html><head><title>8 reasons to include ACT | Brand</title></head><body>
      <main><h1>Expand More Icon</h1></main>
      <div class="content"><h1>8 reasons to include ACT</h1>{PARA * 3}</div></body></html>"""
    a = parse_html(html, location="https://x.com/blog/b")
    assert a.title == "8 reasons to include ACT"
    assert sum(b.word_count for b in a.blocks) >= 360
