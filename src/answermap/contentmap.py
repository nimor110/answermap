"""Content map: clusters, pillar candidates, internal links, cannibalization.

Works on a similarity matrix between articles (from local embeddings) plus the
real internal links found in the articles. No LLM involved: cluster names are
keywords, pillar choices are candidates. Phase 2b lets the LLM name clusters
and confirm pillars.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

import numpy as np

from .checks import norm_url
from .models import Article

STOP = set("""a an the and or of to in on for with by from at as is are be can how what why which
when where who your you our we it its this that these those vs versus guide complete key benefits
best top new more most into about between difference differences explained understanding
introduction overview future role than read see using used use various steps step smarter
enhancing enhance transform transforming traditional advantages advantage right companies
company deployed revolutionizing revolutionize optimizing optimize improve improving elevating
efficient efficiency innovation solutions solution do does will not all any also has have
conclusion faq questions common way ways get started need needs make makes help helps""".split())


@dataclass
class MapSettings:
    cluster_threshold: float = 0.78
    attach_threshold: float = 0.72
    link_threshold: float = 0.82
    cannibalization_threshold: float = 0.88
    max_link_suggestions_per_article: int = 3
    pillar_min_words: int = 1200

    @classmethod
    def from_dict(cls, d: dict) -> "MapSettings":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


# ---------------------------------------------------------------------------

def attach_singletons(S: np.ndarray, clusters: list[list[int]], threshold: float) -> list[list[int]]:
    """Move isolated articles into the closest multi-article cluster when similar enough."""
    groups = [c for c in clusters if len(c) > 1]
    singles = [c[0] for c in clusters if len(c) == 1]
    if not groups:
        return clusters
    left = []
    for i in singles:
        sims = [float(S[i, g].mean()) for g in groups]
        best = int(np.argmax(sims))
        if sims[best] >= threshold:
            groups[best].append(i)
        else:
            left.append([i])
    return sorted(groups, key=len, reverse=True) + left


def agglomerative(S: np.ndarray, threshold: float) -> list[list[int]]:
    """Average-linkage clustering on a similarity matrix."""
    clusters = [[i] for i in range(len(S))]
    while len(clusters) > 1:
        best, pair = -1.0, None
        for a in range(len(clusters)):
            for b in range(a + 1, len(clusters)):
                sim = float(S[np.ix_(clusters[a], clusters[b])].mean())
                if sim > best:
                    best, pair = sim, (a, b)
        if best < threshold or pair is None:
            break
        a, b = pair
        clusters[a] = clusters[a] + clusters[b]
        del clusters[b]
    return sorted(clusters, key=len, reverse=True)


def _terms(text: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z0-9][a-z0-9\-]+", text.lower()) if w not in STOP and not w.isdigit()]
    return words + [f"{a} {b}" for a, b in zip(words, words[1:]) if a != b]


def cluster_label(members: list[Article], corpus: list[Article], k: int = 3) -> str:
    """Keywords that are frequent in this cluster's titles/headings and rare elsewhere."""
    def doc(a: Article) -> set[str]:
        return set(_terms(a.title + " " + " ".join(h.text for h in a.headings if h.level <= 2)))
    df = Counter(t for a in corpus for t in doc(a))
    tf = Counter(t for a in members for t in doc(a))
    n = len(corpus)
    scored = {t: c * math.log((n + 1) / (df[t] + 1)) for t, c in tf.items() if c >= max(2, len(members) // 3) or len(members) <= 2}
    picked: list[str] = []
    for t, _ in sorted(scored.items(), key=lambda x: -x[1]):
        if any(t in p or p in t for p in picked):
            continue
        picked.append(t)
        if len(picked) == k:
            break
    return ", ".join(picked) if picked else members[0].title


# ---------------------------------------------------------------------------

def build_map(articles: list[Article], S: np.ndarray, settings: MapSettings,
              scope: dict[str, str] | None = None) -> dict:
    """`scope`: optional AI judgement per article id, "broad_overview" or "focused"."""
    scope = scope or {}
    n = len(articles)
    ids = [a.id for a in articles]
    url_to_idx = {norm_url(a.url): i for i, a in enumerate(articles) if a.url}

    # real internal links between articles of the set
    links: set[tuple[int, int]] = set()
    for i, a in enumerate(articles):
        for l in a.links:
            j = url_to_idx.get(norm_url(l.href))
            if j is not None and j != i:
                links.add((i, j))
    inlinks = Counter(j for _, j in links)
    outlinks = Counter(i for i, _ in links)

    # clusters: declared (folder/tags) when every article has one, else computed
    declared = all(a.tags.get("cluster") for a in articles) and n > 0
    if declared:
        groups: dict[str, list[int]] = {}
        for i, a in enumerate(articles):
            groups.setdefault(a.tags["cluster"], []).append(i)
        raw = list(groups.values())
    else:
        raw = attach_singletons(S, agglomerative(S, settings.cluster_threshold), settings.attach_threshold)

    clusters = []
    cluster_of = {}
    for cid, members in enumerate(raw):
        for i in members:
            cluster_of[i] = cid
        sub = S[np.ix_(members, members)]
        cohesion = float((sub.sum() - len(members)) / max(1, len(members) * (len(members) - 1)))
        # pillar: declared tag wins, else the most central and broad article
        tagged = [i for i in members if articles[i].tags.get("role") == "pillar"]
        if tagged:
            pillar, reason = tagged[0], "declared as pillar"
        elif len(members) >= 3:
            def pillar_score(i):
                centrality = (S[i, members].sum() - 1) / (len(members) - 1)
                broad = 0.06 if scope.get(articles[i].id) == "broad_overview" else 0.0
                return centrality + 0.05 * math.log(1 + articles[i].word_count) + 0.02 * inlinks[i] + broad
            pillar = max(members, key=pillar_score)
            reason = ("broadest and most central article in the topic (candidate)"
                      if scope.get(articles[pillar].id) == "broad_overview"
                      else "most central article in the topic (candidate)")
        else:
            pillar, reason = None, "cluster too small for a pillar"
        weak_pillar = pillar is not None and not tagged and articles[pillar].word_count < settings.pillar_min_words
        clusters.append({
            "id": cid,
            "label": cluster_label([articles[i] for i in members], articles) if len(members) > 1 else articles[members[0]].title,
            "size": len(members),
            "cohesion": round(cohesion, 3),
            "declared": declared,
            "pillar": ids[pillar] if pillar is not None else None,
            "pillar_reason": reason,
            "missing_pillar": len(members) >= 3 and (pillar is None or weak_pillar),
            "missing_pillar_reason": (f"best candidate has only {articles[pillar].word_count} words "
                                      f"(a pillar should be at least {settings.pillar_min_words})")
                                     if weak_pillar else "",
            "members": [ids[i] for i in sorted(members, key=lambda i: -S[i, members].sum())],
        })

    # missing links
    suggestions = []
    per_article = Counter()
    for c in clusters:
        members = [ids.index(m) for m in c["members"]]
        p = ids.index(c["pillar"]) if c["pillar"] else None
        # a weak pillar is not a real hub: the fix is to write one, not to link everything to it
        if p is not None and not c["missing_pillar"]:
            for i in members:
                if i == p:
                    continue
                if (i, p) not in links:
                    suggestions.append(_sugg(articles, S, i, p, "cluster_to_pillar"))
                if (p, i) not in links:
                    suggestions.append(_sugg(articles, S, p, i, "pillar_to_cluster"))
        hub = p if not c["missing_pillar"] else None
        pairs = sorted(((S[i, j], i, j) for x, i in enumerate(members) for j in members[x + 1:]
                        if i != hub and j != hub), reverse=True)
        for sim, i, j in pairs:
            if sim < settings.link_threshold:
                break
            if (i, j) in links or (j, i) in links:
                continue
            if per_article[i] >= settings.max_link_suggestions_per_article or \
               per_article[j] >= settings.max_link_suggestions_per_article:
                continue
            per_article[i] += 1
            per_article[j] += 1
            suggestions.append(_sugg(articles, S, i, j, "cluster_to_cluster"))

    # cannibalization
    cannibal = []
    for i in range(n):
        for j in range(i + 1, n):
            if S[i, j] >= settings.cannibalization_threshold:
                ti, tj = set(_terms(articles[i].title)), set(_terms(articles[j].title))
                title_overlap = len(ti & tj) / max(1, len(ti | tj))
                cannibal.append({
                    "a": ids[i], "b": ids[j],
                    "a_title": articles[i].title, "b_title": articles[j].title,
                    "similarity": round(float(S[i, j]), 3),
                    "title_overlap": round(title_overlap, 2),
                    "same_cluster": cluster_of[i] == cluster_of[j],
                })
    cannibal.sort(key=lambda x: -x["similarity"])

    def closeness(i):
        """How close an article is to the centre of its topic (pillar, or the topic on average)."""
        c = clusters[cluster_of[i]]
        if c["pillar"] and c["pillar"] != ids[i]:
            return float(S[i, ids.index(c["pillar"])])
        others = [ids.index(m) for m in c["members"] if m != ids[i]]
        return float(S[i, others].mean()) if others else 1.0

    nodes = [{
        "id": ids[i], "title": a.title, "url": a.url, "cluster": cluster_of[i],
        "role": "pillar" if clusters[cluster_of[i]]["pillar"] == ids[i] else "cluster",
        "words": a.word_count, "inlinks": inlinks[i], "outlinks": outlinks[i],
        "closeness": round(closeness(i), 3),
    } for i, a in enumerate(articles)]

    return {
        "settings": settings.__dict__,
        "clusters": clusters,
        "nodes": nodes,
        "links": [{"source": ids[i], "target": ids[j]} for i, j in sorted(links)],
        "suggestions": suggestions,
        "cannibalization": cannibal,
        "orphans": [ids[i] for i in range(n) if inlinks[i] == 0],
    }


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


LINK_LINE = re.compile(r"^\s*(related reading|read more|see also|learn more|related article)", re.I)


BIO_START = re.compile(r"^[A-Z][\w'.-]+(?: [A-Z][\w'.-]+){1,3},? (?:is|was|has|leads|works|joined|writes|serves)\b")
BIO_WORDS = re.compile(r"\b(experience|years|leads|lead|manager|director|head of|specialist|writer|editor|"
                       r"strategist|consultant|founder|ceo|cmo|vp|currently|joined|passionate|based in)\b", re.I)


def _is_author_bio(text: str, index: int, total: int) -> bool:
    """A short third-person description of the writer near the end of the article
    ("Jane Doe is a content strategist with ten years of experience...")."""
    return index >= total - 4 and len(text.split()) <= 120 and bool(BIO_START.match(text)) \
        and len(BIO_WORDS.findall(text)) >= 2


def _text_blocks(x: Article, min_words: int = 8):
    out = []
    n = len(x.blocks)
    for i, blk in enumerate(x.blocks):
        t = " ".join(blk.items) if blk.kind == "list" else blk.text
        if not t or LINK_LINE.match(t):      # cross-links between articles are not copies
            continue
        if blk.kind == "paragraph" and _is_author_bio(t, i, n):   # the same author's bio is not a copy
            continue
        if len(t.split()) >= (3 if blk.kind == "heading" else min_words):
            out.append((blk.kind, t, _plain(t)))
    return out


def boilerplate(articles: list[Article], min_articles: int = 3) -> set[str]:
    """Passages repeated in many articles on purpose (calls to action, standard intros)."""
    seen = Counter(p for a in articles for p in {p for _, _, p in _text_blocks(a)})
    return {p for p, n in seen.items() if n >= min_articles}


def find_copied_text(a: Article, b: Article, ignore: set[str] | None = None, min_words: int = 8,
                     ratio: float = 0.95) -> dict:
    """Passages that appear in both articles word for word (ignoring spaces, punctuation, case).
    Passages in `ignore` (boilerplate used across the blog) are skipped."""
    from difflib import SequenceMatcher
    ignore = ignore or set()

    def blocks(x: Article):
        return [blk for blk in _text_blocks(x, min_words) if blk[2] not in ignore]

    bb = blocks(b)
    exact_b = {p for _, _, p in bb}
    found, words = [], 0
    for kind, text, plain in blocks(a):
        match = next(((t, 1.0) for _, t, q in bb if q == plain), None) if plain in exact_b else None
        if match is None:
            for _, t, q in bb:
                if abs(len(plain) - len(q)) < 0.1 * len(plain):
                    r = SequenceMatcher(None, plain, q).ratio()
                    if r >= ratio:
                        match = (t, round(r, 3))
                        break
        if match:
            found.append({"kind": kind, "text": text, "text_b": match[0], "similarity": match[1],
                          "words": len(text.split())})
            words += len(text.split())
    # a repeated heading alone, or a few repeated words, is not duplicate content
    body_words = sum(f["words"] for f in found if f["kind"] != "heading")
    if body_words < 20:
        found, words = [], 0
    shorter = min(a.word_count, b.word_count) or 1
    return {"blocks": found, "words": words, "share": round(words / shorter, 2)}


def copied_pairs(articles: list[Article], ignore: set[str]) -> list[dict]:
    """All article pairs sharing identical passages (exact match after normalisation)."""
    owner: dict[str, list[int]] = {}
    for i, a in enumerate(articles):
        for _, _, p in _text_blocks(a):
            if p not in ignore:
                owner.setdefault(p, [])
                if i not in owner[p]:
                    owner[p].append(i)
    pairs: dict[tuple[int, int], int] = Counter()
    for p, idx in owner.items():
        if len(idx) == 2:
            pairs[tuple(idx)] += 1
    out = []
    for (i, j) in pairs:
        c = find_copied_text(articles[i], articles[j], ignore)
        if c["blocks"]:
            out.append({"a": articles[i].id, "b": articles[j].id, "a_title": articles[i].title,
                        "b_title": articles[j].title, **c})
    return sorted(out, key=lambda x: -x["words"])


def compare_pair(a: Article, b: Article, encode, judgments: dict[str, dict] | None = None,
                 ignore: set[str] | None = None) -> dict:
    """Why two articles are similar: matching headings, matching paragraphs, shared concepts.

    `encode(texts) -> normalized vectors`. A rule-based suggestion says whether to merge,
    differentiate or keep both.
    """
    judgments = judgments or {}
    generic = re.compile(r"^(read more|conclusion|faq|frequently asked|related|summary|in short|introduction|"
                         r"key takeaways|final thoughts|learn more|get in touch|contact)", re.I)
    ha = [h.text for h in a.headings if h.level >= 2 and not generic.match(h.text)]
    hb = [h.text for h in b.headings if h.level >= 2 and not generic.match(h.text)]
    pa = [p.text for p in a.blocks if p.kind == "paragraph" and len(p.text.split()) >= 15]
    pb = [p.text for p in b.blocks if p.kind == "paragraph" and len(p.text.split()) >= 15]

    def best_pairs(xa, xb, threshold, limit):
        if not xa or not xb:
            return []
        M = encode(xa) @ encode(xb).T
        out, used_a, used_b = [], set(), set()
        for flat in np.argsort(-M, axis=None):
            i, j = divmod(int(flat), M.shape[1])
            if M[i, j] < threshold or len(out) >= limit:
                break
            if i in used_a or j in used_b:
                continue
            used_a.add(i)
            used_b.add(j)
            out.append({"a": xa[i], "b": xb[j], "similarity": round(float(M[i, j]), 3)})
        return out

    headings = best_pairs(ha, hb, 0.80, 8)
    paragraphs = best_pairs(pa, pb, 0.80, 4)
    copied = find_copied_text(a, b, ignore)
    ja, jb = judgments.get(a.id, {}), judgments.get(b.id, {})
    ea = {e.lower(): e for e in ja.get("entities", [])}
    shared = [ea[e.lower()] for e in jb.get("entities", []) if e.lower() in ea]
    same_angle = ja.get("stage") == jb.get("stage") and ja.get("intent") == jb.get("intent")
    if copied["blocks"]:
        suggestion = "rewrite"
        why = (f"{copied['words']} words appear in both articles word for word (duplicate content). Search engines "
               "may treat one as a copy of the other: rewrite or remove the repeated passages, then decide "
               "whether the two articles should be merged.")
    elif same_angle and len(headings) >= 3:
        suggestion = "merge"
        why = "Same stage and intent, and many sections cover the same points: one stronger article would serve the reader better."
    elif same_angle:
        suggestion = "differentiate"
        why = "Same stage and intent: give each article a clearly different angle, or merge them."
    else:
        suggestion = "keep"
        why = (f"They serve different moments ({ja.get('stage', '?')}/{ja.get('intent', '?')} vs "
               f"{jb.get('stage', '?')}/{jb.get('intent', '?')}): keep both, link them, and make the difference explicit in titles.")
    return {"kind": "copied_text" if copied["blocks"] else "same_topic", "copied": copied,
            "shared_headings": headings, "similar_paragraphs": paragraphs, "shared_entities": shared,
            "suggestion": suggestion, "why": why,
            "a": {"stage": ja.get("stage"), "intent": ja.get("intent"), "words": a.word_count},
            "b": {"stage": jb.get("stage"), "intent": jb.get("intent"), "words": b.word_count}}


def _sugg(articles, S, i, j, kind):
    return {"source": articles[i].id, "target": articles[j].id, "type": kind,
            "source_title": articles[i].title, "target_title": articles[j].title,
            "target_url": articles[j].url, "similarity": round(float(S[i, j]), 3),
            "anchor_hint": articles[j].title}
