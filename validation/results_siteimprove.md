# Validation round 1: Siteimprove blog, 30 Nov 2026

One reviewer (the author of the tool's brief, a marketing graduate), 8 articles, 5 criteria judged
by reading. The reviewer skimmed the articles, as a reader or an AI answer would. The tool's scores
were hidden while rating. The AI reading was done by gemini-3.1-flash-lite.

| Criterion | Rated pairs | Same level | Within one level |
|---|---|---|---|
| Specific, descriptive title | 7 | 6 (86%) | 6 |
| Answer first, then detail | 6 | 1 (17%) | 5 |
| Clear definitions and named real examples | 6 | 2 (33%) | 6 |
| Statistics with verifiable sources | 6 | 1 (17%) | 4 |
| Neutral comparisons | 4 | 0 | 3 |
| **All** | **29** | **10 (34%)** | **24 (83%)** |

## What the differences show

- **Titles: reliable.** The tool and the reviewer agree on 6 of 7.
- **Answer first and definitions: the tool is stricter.** In most cases the reviewer said Good and
  the tool said Partial. Either the AI is too demanding, or a quick skim is too generous. A second
  model on the same articles will help decide.
- **Statistics: a flaw in the criterion, not in the reading.** The tool gives Missing when an article
  has no statistics at all, for example the EU Directive FAQ. The reviewer read the criterion as
  "claims are sourced" and gave Good. "No statistics" and "statistics without a source" are different
  things. The criterion needs a "not applicable" case.
- **Neutrality: the criterion is ambiguous.** The reviewer marked two articles "not applicable",
  because they contain no comparison. On four others the reviewer was harsher than the tool. The
  definition (balanced comparisons, or no self-promotion?) needs to be made explicit.

## Round 2: after fixing the two criteria

- **Statistics:** an article with no figures is now "not applicable" instead of Missing. 3 of the
  sample's articles moved to not applicable, exactly the ones the reviewer rated Good because they
  were well sourced without numbers.
- **Neutrality** is now "Informative, not promotional". Not naming competitors is no longer a fault;
  self-promotion woven into the explanation, or the company's own articles as the main evidence,
  gives Partial. Asked again, the reviewer judged all articles neutral except the ones that lean on
  self-citation. The tool now gives Partial to 5 of 8, citing product links or brand context woven
  in, and Good to the 3 that stay on topic. That is the same reading.
- **The AI is not fully stable.** With temperature 0, but a different model alias on the day
  (gemini-flash-lite-latest instead of gemini-3.1-flash-lite, through the fallback list), the title
  score changed on 2 of 7 articles. Agreement with the reviewer on titles went from 6 of 7 to 4 of 7.
  Single AI scores should be read as estimates; scores over many articles are more stable.
- Overall exact agreement on the four criteria compared in both rounds: 40% before, 39% after. 83% to
  100% are within one level.

## Limits

One reviewer, a quick reading, 8 articles: a first signal, not proof. The next steps are to fix
the two criteria, re-score with a larger model, and ideally add a second reviewer.
