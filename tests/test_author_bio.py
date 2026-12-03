from answermap.contentmap import _is_author_bio
from answermap.parse import parse_html


def test_author_bio_is_not_copied_text():
    bio = ("Elizabeth Irvine is a senior B2B SaaS marketing leader with over 15 years of experience driving demand. "
           "She currently leads growth marketing at Siteimprove.")
    assert _is_author_bio(bio, 18, 20)
    assert not _is_author_bio(bio, 2, 20)                      # not at the end: real content
    assert not _is_author_bio("Mobile robots are a key part of modern warehouses and factories today.", 19, 20)


def test_author_box_dropped_by_parser():
    html = ("<html><body><main><h1>T</h1><p>" + "Useful text about the subject. " * 20 + "</p>"
            "<div class='bd-author'><p>Jane Doe is a writer.</p></div></main></body></html>")
    a = parse_html(html, location="x")
    assert "Jane Doe" not in a.text
