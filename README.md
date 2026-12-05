# AnswerMap

A content audit for company blogs, built for the way people now find answers: through Google's
AI Overviews as much as through the ten blue links.

It reads a blog, scores every article against a set of criteria for clear, citable content,
maps how the articles connect, and checks which sources Google's AI answers actually cite on the
blog's topics: the brand, its competitors, or someone else. It suggests; the editor decides.

**[Open the demo](https://nimor110.github.io/answermap/)** (an audit of the Mobile Industrial
Robots blog, 64 articles) · **[Read the case study](CASE_STUDY.md)**

The demo is read-only and needs no account. AnswerMap is an independent project, not affiliated with
the companies analysed.

## What it does

| Section | Question it answers |
|---|---|
| Overview | Where does the blog stand, and which few changes matter most? |
| Content quality | Which criteria does the blog meet, article by article, with the evidence for every score? |
| Topics and links | Which topics are covered, which lack a pillar page, which internal links are missing, which articles repeat each other? |
| AI search visibility | When Google answers with an AI Overview, whom does it cite: the brand, named competitors, other vendors, media, forums? |
| Action plan | Everything above as a prioritised list of fixes |
| Method | How every score is made, its source, and how much weight it carries (editable) |

## How it scores

- **Criteria live in [principles.yaml](principles.yaml)**, not in the code. Each one has a 0 to 2
  scale, a weight, a method (code, AI reading, or both) and an evidence level: established
  practice, external study, or hypothesis still to be tested.
- **Code first, AI second.** Headings, FAQ blocks, placeholders, links and sources are checked by
  code: free and repeatable. An AI model (Gemini) is used only where reading is needed, such as
  "does the article answer first?", and every AI score must quote the passage it is based on.
  Quotes that are not in the article are flagged.
- **Weights can be changed** per analysis, or a criterion switched off, and the scores are
  recalculated without reading the articles again.
- **The scores were checked against a human reader.** See the validation in the
  [case study](CASE_STUDY.md#does-it-score-like-a-person) and in
  [validation/results_siteimprove.md](validation/results_siteimprove.md).

## Running it on your computer

Needs Python 3.11 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .[dev]
.\.venv\Scripts\answermap.exe serve
```

The interface opens in the browser. From **New analysis** you choose a blog address (or a local
folder of .docx, .md or .html drafts), the parts to run, and the weights. On Windows,
`Start AnswerMap.bat` does the same with a double click.

Optional keys, stored only in a local `.env` file (see [.env.example](.env.example)):

| Key | For | Free tier |
|---|---|---|
| `GEMINI_API_KEY` | AI reading of articles, topic names | Google AI Studio |
| `SERPAPI_API_KEY` | Google AI Overview audit | 250 searches a month |

Without keys the code-based checks and the content map still work.

### Command line

```powershell
.\.venv\Scripts\answermap.exe audit --site https://example.com --include /blog/ --limit 40
.\.venv\Scripts\answermap.exe judge --yes          # AI reading (cached, never paid twice)
.\.venv\Scripts\answermap.exe ai-audit --topic "versus" --budget 30 --yes
.\.venv\Scripts\answermap.exe build-demo --run 2 --out docs
.\.venv\Scripts\python.exe -m pytest
```

`build-demo` writes a static copy of the interface with one analysis. It leaves out the full
article texts, so a public demo shows the overlapping passages without republishing anyone's
articles.

## How it is built

| Part | What it does |
|---|---|
| `connectors/` | Article sources: a polite crawler (sitemap, robots.txt, pauses between requests, newest articles first, publication date filter) and a local folder reader |
| `parse/` | One model for every format: headings, paragraphs, lists, tables, links, structured data. Removes navigation, author boxes and related-article widgets |
| `checks.py` | Code-based criteria, each score with its evidence |
| `embed.py`, `contentmap.py` | Local embeddings (no API), topics, pillar pages, missing links, copied passages, articles that compete for the same searches |
| `llm.py`, `judge.py` | AI reading with a cache, model fallback and quote verification |
| `serp.py`, `aiaudit.py` | AI Overview audit through SerpApi: cited sources, competitors, share of voice, stability between phrasings, brand name ambiguity |
| `server.py`, `web/` | Local interface (no build step) and static demo |
| `validation.py` | Scoring sheet for a human reviewer, and agreement measurement |
| `storage.py` | SQLite; every analysis is kept |
