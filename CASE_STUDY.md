# Case study: auditing a B2B blog for AI search

## The problem

When someone searches "AMR vs AGV" today, Google often answers before the list of links, with an
AI Overview that quotes a handful of sources. A company can rank in the top 10 and still be absent
from that answer. Most content audits do not look at this. They check keywords and links, not
whether an article is written in a form an AI answer can quote, or who gets quoted instead.

My MSc thesis studied how Google's AI Overviews pick their sources. AnswerMap turns that manual
method into a tool that can be run on any blog, repeated over time, and checked.

## What I built

A tool that reads a company blog and answers four questions:

1. **Is each article easy to quote?** Clear title, answer first, defined terms with real examples,
   sourced figures, headings a reader can scan, informative rather than promotional. 15 criteria,
   each with its evidence, written in an editable file rather than in the code.
2. **Does the blog hang together?** Topics, pillar pages, internal links that are missing, and
   articles that repeat each other word for word.
3. **Who do Google's AI answers cite on the blog's topics?** The brand, its competitors, other
   vendors, media, forums or official bodies.
4. **What to do first?** One action plan, ordered by expected impact.

Code checks what can be counted. An AI model reads only where judgement is needed, and must quote
the passage behind every score.

## What it found on the MiR blog

[Mobile Industrial Robots](https://mobile-industrial-robots.com) sells autonomous mobile robots. I
analysed 64 English articles and ran 14 Google searches on one topic, AMR versus AGV, on 26 November
and again on 5 December 2026. [Open the demo](https://nimor110.github.io/answermap/) to see the full result.

- **Being cited goes with ranking.** Google showed an AI Overview for all 14 searches. MiR is cited in
  5, and each time it also ranks in the top 10. In the 7 searches where it is not in the top 10, it is
  never cited; KUKA is cited in 3 of them. The opening is in the searches
  the blog does not reach yet, not in how the ranking articles are written.
- **The result held over time.** The 12 searches run on both dates gave the same answer on whether
  MiR is cited, 12 out of 12.
- **61 of 64 articles cite no outside source.** I checked a sample directly in the page code to rule
  out a counting error. Research on generative search (Aggarwal et al., 2024) found that citing
  sources raises visibility in AI answers.
- **Three pairs of articles publish the same passages**, which makes them compete with each other.
- **The brand name alone is ambiguous.** Searching "MiR" returns the space station, not the company.
  "MiR AMR" returns the company every time, so titles and opening lines should use the longer form.

A first version of this summary said MiR "ranks but is not cited". Looking search by search showed
that was misleading: every AI answer that cites MiR is for a search where MiR also ranks. I corrected the tool's wording so it
reports the pattern in the data rather than a contrast that is not there.

## Does it score like a person?

An AI score is only useful if it matches what a careful reader would say. I rated 8 articles from
a second blog (Siteimprove) myself, without seeing the tool's scores, on the 5 criteria that need
reading. [Full results](validation/results_siteimprove.md).

- **First round: 34% exact agreement, 83% within one level.** Titles agreed on 6 of 7 articles.
- **The disagreements showed two flawed criteria, not a flawed reader.** The tool gave "missing" to
  articles that have no statistics at all, and treated "no competitor mentioned" as a lack of
  neutrality. I rewrote both: no statistics now means "not applicable", and neutrality now means
  "informative, not promotional". After the change the tool's neutrality ratings matched mine.
- **The AI is not perfectly stable.** The same model family, called on a different day, changed the
  title score on 2 of 7 articles. Single scores are estimates; averages over many articles are
  more reliable.

The test also exposed a bug: an author biography at the end of every article was flagged as copied
text. The parser now recognises author boxes.

## Limits

- One reviewer, 8 articles, a quick reading. It is a first signal, not proof. A second reviewer and
  a larger model are the next steps; the free tier of the larger model ran out before the test
  could finish.
- AI Overviews change with time and wording. The tool records two phrasings of each search to
  show how stable an answer is, but one run is a snapshot.
- Only Google's AI Overviews are audited so far, not ChatGPT or Perplexity.
- The audit used free tiers throughout: 14 searches on one topic, not the whole blog.

## How it was made

I designed the method, the criteria and the interface, ran the analyses and did the validation. The
code was written with an AI coding assistant (Claude Code), which is also how I would expect a
marketing team to build small internal tools today. Everything runs on free tiers.
