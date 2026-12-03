import numpy as np

from answermap.contentmap import MapSettings, agglomerative, attach_singletons, build_map
from answermap.models import Article, Block, Link


def art(slug, words=300, links=(), tags=None):
    body = Block("paragraph", text="word " * words,
                 links=[Link(href=f"https://ex.com/blog/{l}", text=l, internal=True) for l in links])
    return Article(source="web", location=slug, url=f"https://ex.com/blog/{slug}", title=slug.replace("-", " "),
                   blocks=[Block("heading", text=slug, level=1), body], tags=tags or {})


# two clear topics (a*, b*) plus one outlier (z)
S = np.array([
    [1.00, 0.90, 0.88, 0.85, 0.30, 0.30, 0.20],
    [0.90, 1.00, 0.86, 0.84, 0.30, 0.30, 0.20],
    [0.88, 0.86, 1.00, 0.83, 0.30, 0.30, 0.20],
    [0.85, 0.84, 0.83, 1.00, 0.30, 0.30, 0.20],
    [0.30, 0.30, 0.30, 0.30, 1.00, 0.91, 0.20],
    [0.30, 0.30, 0.30, 0.30, 0.91, 1.00, 0.20],
    [0.20, 0.20, 0.20, 0.20, 0.20, 0.20, 1.00],
])


def test_agglomerative_groups_topics():
    groups = agglomerative(S, 0.78)
    assert sorted(map(sorted, groups)) == [[0, 1, 2, 3], [4, 5], [6]]


def test_attach_keeps_outlier_alone():
    groups = attach_singletons(S, agglomerative(S, 0.78), 0.72)
    assert [6] in groups


def test_build_map_links_pillar_and_cannibalization():
    articles = [
        art("a-guide", words=2000, links=["a-one"]),
        art("a-one", links=["a-guide"]),
        art("a-two"),
        art("a-three"),
        art("b-one"),
        art("b-two"),
        art("z-other"),
    ]
    m = build_map(articles, S, MapSettings(cannibalization_threshold=0.89))
    big = m["clusters"][0]
    assert big["size"] == 4
    assert big["pillar"] == articles[0].id            # longest and most central
    assert not big["missing_pillar"]
    # existing links are not suggested again
    pairs = {(s["source"], s["target"]) for s in m["suggestions"]}
    assert (articles[1].id, articles[0].id) not in pairs
    assert (articles[2].id, articles[0].id) in pairs   # cluster -> pillar missing
    # 0.90 and 0.91 pairs are flagged
    flagged = {frozenset((c["a"], c["b"])) for c in m["cannibalization"]}
    assert frozenset((articles[0].id, articles[1].id)) in flagged
    assert frozenset((articles[4].id, articles[5].id)) in flagged
    assert articles[6].id in m["orphans"]


def test_declared_clusters_win():
    articles = [art(f"x{i}", tags={"cluster": "c1" if i < 3 else "c2"}) for i in range(4)]
    m = build_map(articles, np.eye(4), MapSettings())
    assert sorted(c["size"] for c in m["clusters"]) == [1, 3]
    assert all(c["declared"] for c in m["clusters"])
