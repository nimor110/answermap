"""Cheap, deterministic enrichment applied after parsing.

- Language detection from the text itself (pages often declare lang="en" even
  for posts written in another language).
- A first guess of content type: article vs news/event post. Phase 2 lets the
  LLM confirm or correct this guess.
"""

from __future__ import annotations

import re

from ..models import Article

STOPWORDS = {
    "en": "the and of to in is for that with are this on as be by it from or can your".split(),
    "da": "og i at det er en til på med af for ikke den som de vi har kan".split(),
    "de": "der die und in den von zu das mit ist sich des auf für nicht ein eine".split(),
    "it": "di e il la che per un una in del della con non sono le gli è".split(),
    "es": "de la que el en y los del se las por un para con una es".split(),
    "fr": "de la le et les des en un une du est pour que dans qui pas".split(),
}
CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")
KANA = re.compile(r"[぀-ヿ]")
HANGUL = re.compile(r"[가-힯]")

NEWS_PATTERN = re.compile(
    r"\b(announce[sd]?|launch(es|ed)?|achieves?|certification|award(s|ed)?|"
    r"press release|webinar|trade ?show|exhibition|booth|join us|visit us|"
    r"partnership with|appoints?|review:|h[12] \d{4}|q[1-4] \d{4})\b", re.I)


def detect_language(text: str) -> str | None:
    sample = text[:5000]
    if not sample.strip():
        return None
    cjk = len(CJK.findall(sample))
    if cjk > 0.2 * len(sample.replace(" ", "")):
        if KANA.search(sample):
            return "ja"
        if HANGUL.search(sample):
            return "ko"
        return "zh"
    words = re.findall(r"[a-zA-ZæøåäöüßàèéìòùñçÆØÅ]+", sample.lower())
    if len(words) < 20:
        return None
    scores = {lang: sum(1 for w in words if w in set(sw)) for lang, sw in STOPWORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] >= 0.05 * len(words) else None


def guess_content_type(article: Article) -> tuple[str, str]:
    title = article.title or ""
    if NEWS_PATTERN.search(title):
        return "news", f"title matches news/event wording: '{title}'"
    if re.search(r"\b20\d{2}\b", title) and article.word_count < 900:
        return "news", "title contains a year and the post is short"
    if article.word_count < 300:
        return "short", f"very short post ({article.word_count} words)"
    return "article", ""


def enrich(article: Article) -> Article:
    detected = detect_language(article.title + "\n" + article.text)
    if detected:
        article.lang = detected
    article.content_type, article.content_type_reason = guess_content_type(article)
    return article
