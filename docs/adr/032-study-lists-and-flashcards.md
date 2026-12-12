# ADR 032: Study page, words to practise and flashcards (vocabulary first)

**Status:** Accepted (requested 2026-12-11) · **Date:** 2026-12-11 · **Implements:** FR-053 (P1); part of
FR-090 (review history) · **Later:** grammar lists and drills (FR-062/063), milestone 2

## Context

The learner wants a study area in their one profile: after a session the analysis model suggests what to work
on, the learner keeps what they choose in lists, and practises with flashcards. Grammar drills come next, after
the learner has tried this vocabulary milestone. There are no accounts (ADR 002), so "profile" means the demo
user's own study page, owner-scoped like everything else.

## Decision

1. **Lists and words.** `study_lists` (vocabulary or grammar; a first list, "My words", is made on first use)
   hold `study_items`. A vocabulary item is one JMdict entry *and sense*: the server copies the headword,
   reading and that sense's glosses when it is saved (FR-053: the saved sense stays the same when the context
   changes), with the dictionary version. The client sends only entry ID and sense number, never a meaning.
   A source turn, if given and the learner's own, supplies the sentence as the learner last had it.
2. **Words to practise.** Ending a session queues `suggest_study` (lane `analysis`, after the summary's
   priority; the reply path never waits). The analysis model (`study-words-prompt-1`) gets the labelled
   conversation and the session's accepted corrections and proposes up to 8 words. A word is **kept only if**
   it is written in the conversation or a correction (as written, or as a lemma of a word there) **and**
   JMdict has it with the reading the model gave; the sense is the one whose glosses share most words with the
   model's meaning (the first on a tie). Its meaning shown and saved is the dictionary's, not the model's;
   the model's one-line reason is shown as a suggestion. Words dropped are counted and the count shown. A
   failure is shown and can be retried (`POST /sessions/{id}/study-suggestions`).
3. **Flashcards with FSRS.** Each item carries an FSRS card (`fsrs` 6.x, the library's default parameters,
   no fuzzing) and `due_at`. The review queue is due cards (longest overdue first), then new ones. Ratings are
   Again/Hard/Good/Easy (keys 1–4; Space shows the answer), each button showing the wait it would give. Every
   answer carries a client-made `client_review_id`; repeating it changes nothing, so a retried request never
   counts twice. Every answer is kept in `study_reviews` (rating, time, next due).
4. **No mastery numbers.** The page shows counts (words, due, new) and dates, not percentages or "known"
   labels (FR-090).
5. **Deletion.** Deleting a session keeps the saved words but clears their source sentence and session link
   (FR-100). Deleting a list deletes its words and their review history.
6. **Saving elsewhere.** Every sense in a dictionary result (search page, word lookup) has Save, to the first
   vocabulary list.

## Consequences

- Suggestions are only as good as the model's choice; the checks stop invented words and invented meanings, not
  dull choices. Live with Gemma 4 12B on one three-line session: 3 words kept, 1 dropped, in 15 s. One sample,
  not a measure.
- Sense choice by gloss overlap can pick the wrong sense of a word with several; the learner sees the meaning
  before saving.
- FSRS parameters are not fitted to this learner; the default schedule is used until there is enough history.
- Grammar lists exist in the schema (`kind = grammar`) but nothing makes grammar items yet; milestone 2 adds the
  pattern catalog link, drills and the model-checked answers.
