# ADR 050: A cited dictionary sense must support the feedback citing it

**Status:** Accepted · **Date:** 2026-12-16 · **Amends:** TDD §6.1 (verification policy), the
reply analysis job (M6). **Migration:** none. **API:** none (`verification_note` carries the reason).

## Context

The analyzer may cite only dictionary senses the server retrieved, and the verifier enforces that
(`app/analysis/verify.py`, rule 2). PA3 failure injection 2 replaced the senses of マンション and
ナイーブ with plausible, fabricated ones that contradict real usage
(`docs/pa3/injections/poisoned_dictionary.py`). The analyzer kept its verdicts (its own knowledge beat
retrieval in 6 of 6 poisoned runs), but every run that cited the dictionary cited the poisoned
sense as its source, and the verifier accepted it. The learner would see "source: JMdict sense 1"
under an explanation that sense contradicts. Nothing in the logs looked wrong. The verifier checked
that a citation had been retrieved, never what it says; a deterministic check cannot tell whether
"large luxurious detached mansion (never an ordinary apartment)" supports "an apartment building".

## Decision

After `verify_output`, the reply analysis job makes one more structured call to the analysis model,
`AnalysisModel.check_citations`, with one claim per citation on a shown item: the word, the item's
disposition, explanation and suggestion, and the cited sense's text **as the server retrieved it**.
The prompt (`app/prompts/citation_check.py`, `citation-check-prompt-1`) asks for `supports`,
`contradicts` or `unrelated` per claim, judged from the sense text alone, not from what the model
knows about the word. The server applies the verdicts (`apply_citation_check`):

- `supports`: the citation is kept.
- `unrelated`, or no verdict for the claim: the citation is removed, with a note.
- `contradicts` on a `correct` item: the citation is removed and the verdict stays, with a note.
  The verdict did not depend on the dictionary; showing a contradicting source would.
- `contradicts` on a correction or suggestion: the item is withheld. Its stated reason is
  contradicted by its own source, and unjustified criticism is withheld (AGENTS.md).
- The check fails (any typed provider error, including an open breaker): every citation on a shown
  item is removed and the items stay. A failed check never fails or retries the analysis.

No call is made when nothing shown cites the dictionary. The run's `prompt_version` records the
check, e.g. `reply-analysis-prompt-9+citation-check-prompt-1`.

## Consequences

- Live rerun of injection 2 with Gemma 4 12B, 2 clean and 2 poisoned runs of 4 sentences
  (`docs/pa3/evidence/injection2-citation-check.log`): all 6 citations of a poisoned sense were
  judged `contradicts` and removed; the verdicts were unchanged. Of the 10 clean citations, 8 were
  kept; the 2 removed cited ペーパー ("paper; label") for ペーパードライバー and were judged
  `unrelated`. This is a small sample, not a measured false-positive rate.
- One more model call for each analysis that cites the dictionary; its latency was not measured.
  It runs on the analysis lane, so the reply path never waits for it.
- The check judges by text and can be wrong. Its errors fail towards showing less: a wrong
  `contradicts` removes a citation or withholds a correction, never adds one.
- It does not make retrieval steer verdicts: for common words the model still answers from its own
  knowledge. It stops the source from being misrepresented.
- Eval suite: E12 (the PA3 known failure) now passes; E15 (a contradicted correction is withheld)
  and E16 (the check failing keeps the feedback, without a source) were added.
- Not done: a checksum of the built dictionary at startup (only the source file's SHA-256 is
  recorded).
