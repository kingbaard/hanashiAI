# ADR 033: Grammar lists and model-checked drills

**Status:** Accepted (requested 2026-12-11) · **Date:** 2026-12-11 · **Implements:** FR-062, FR-063 (P1)
· **Builds on:** ADR 032 (study lists, FSRS)

## Context

Milestone 2 of the study feature. The learner chose "mixed, model-checked" drills: the model writes
fill-in-the-blank and "say this using the pattern" exercises with model answers; an exact match passes at once;
other answers are judged by the analysis model, which accepts valid alternatives; the learner can overrule.

## Decision

1. **A curated catalogue** (`app/domain/grammar_catalog.py`, `grammar-catalog-1`, FR-062): 33 points, each with a
   hand-written explanation and example. 17 carry the rule-based detector's pattern ("checkable"); 16 cannot be
   detected (particles such as に/で, は/が, giving and receiving, ～たら …). Served at `GET /study/grammar-points`.
2. **Grammar items** live in grammar lists ("My grammar" is made with "My words"): `entry_id` is the point's ID,
   `sense_index` 1, and the label and explanation come from the catalogue. Saved from "To practise" after a
   session, or with Save on a pattern in the session's Grammar tab (with the reply it was used in).
3. **Suggestions after a session.** The `suggest_study` job also asks `study-grammar-prompt-1` for up to 4 points;
   the JSON schema allows only catalogue IDs and the server drops any other and any repeat.
4. **Exercises** (`drill-write-prompt-2`, temperature 0.6) alternate between fill-in-the-blank and "say this".
   Before one is shown the server checks it: exactly one ＿＿; for checkable points, each model answer (filled in)
   must contain the pattern; then each model answer is put to the judge prompt and kept only if called right
   (this caught wrong fillers live; it is the same model, so not a guarantee). If nothing survives, the model is
   asked once more with the reason; then 503 `drill_unavailable`, and the page offers Try again. Model answers
   are not sent to the browser until the exercise is answered.
5. **Answers.** Compared after NFKC, without spaces or final punctuation, with each model answer (the filler or
   the whole sentence): a match is right (`verdict_source = exact`) with no model call. Otherwise
   `drill-judge-prompt-3` returns correct / incorrect / unsure, whether the point is used and whether the answer
   does what was asked; "correct" without both counts as incorrect. One answer per exercise: the same answer again
   returns the same result, a different one is 409. The verdict is shown as the AI's, "it can be wrong".
6. **Overruling** (`PUT /study/drills/{id}/overrule`) stores the learner's call beside the verdict, which is kept.
7. **Scheduling.** The final call (the learner's, else the verdict) rates the point with the FSRS review endpoint:
   right → Good, not quite → Again, not sure → Hard. Words and grammar have separate queues (`kind`).
8. **Detector fix.** The detector's "verb" step also accepts passive/causative endings (れる, られる, せる, させる),
   so 説明されました and 完成させなければなりません are found; matches extend back to the verb
   (`grammar-patterns-2`, also used by the Grammar tab). Found while checking exercises: the model's correct
   answers were being refused.

## Consequences

- Live with Gemma 4 12B (one run each, not a benchmark): 32 of 32 exercises made with no refusal after the fixes
  (median 2.1 s, at most 3.0 s, including the answer checks); answers judged in about 0.6 s; off-task answers
  called wrong. Before the checks it offered a wrong filler (～にくれました) and once a typo (お手洗子), which the
  judge also passed: model answers can still be wrong, and so can verdicts. Hence the overrule.
- Exercises follow the learner's level from the profile and use polite Japanese; a register choice may come later.
- No mastery percentages; drill history is kept per exercise (`study_drills`).
