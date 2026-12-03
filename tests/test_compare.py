import numpy as np

from answermap.contentmap import compare_pair
from answermap.parse import parse_markdown


def fake_encode(texts):
    """Bag-of-words vectors: identical texts get similarity 1, unrelated ones 0."""
    import zlib
    v = np.zeros((len(texts), 256))
    for i, t in enumerate(texts):
        for w in t.lower().split():
            v[i, zlib.crc32(w.encode()) % 256] += 1   # fixed size, like a real embedding model
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def doc(title, extra):
    shared = ("Warehousing stores goods safely before they are shipped to customers across many "
              "regions and markets today.")   # at least 15 words: shorter paragraphs are ignored
    return parse_markdown(f"# {title}\n\n## Key differences explained\n\n{shared}\n\n## Read more\n\n"
                          + (extra + " ") * 3, location=title)


def test_compare_finds_matching_sections_and_paragraphs():
    a, b = doc("A", "Storage is about space."), doc("B", "Logistics is about moving goods.")
    J = {a.id: {"stage": "awareness", "intent": "informational", "entities": ["Warehousing", "AMR"]},
         b.id: {"stage": "awareness", "intent": "informational", "entities": ["warehousing"]}}
    out = compare_pair(a, b, fake_encode, J)
    assert [h["a"] for h in out["shared_headings"]] == ["Key differences explained"]   # "Read more" ignored
    assert out["similar_paragraphs"][0]["similarity"] > 0.99
    assert out["shared_entities"] == ["Warehousing"]
    assert out["suggestion"] == "differentiate"


def test_compare_keeps_articles_for_different_readers():
    a, b = doc("A", "x"), doc("B", "y")
    J = {a.id: {"stage": "awareness", "intent": "informational"}, b.id: {"stage": "decision", "intent": "commercial"}}
    assert compare_pair(a, b, fake_encode, J)["suggestion"] == "keep"
