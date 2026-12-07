# ADR 008: Check whether a reply answers the partner

**Status:** Accepted · **Date:** 2026-12-07 · **Amends:** PRD §4.4 (adds FR-03A), §6.2; TDD §4.1 (`feedback_items`), §6.1, §6.3; API spec (`Assessments`, `FeedbackItemOut`, `CategoryCount`, `SessionSummary`)

## Context

In a restaurant session the AI partner asked 「辛さはどうしますか？」 and then 「ご飯と一緒にどうですか？」.
The learner answered neither: they ordered gyoza, then asked for the bill. Every reply was
grammatical, natural and polite, so all four analysis categories reported "ok". The summary
even said the learner "responded to the partner's suggestions about rice". As a conversation
it failed: the learner ignored every question. The analyzer looked at each reply only as a
sentence, not as a turn in an exchange.

## Decision

1. **A fifth analysis category, `responsiveness`** (UI: "Answering your partner"), assessed for
   every learner reply alongside grammar, naturalness, register and loanword usage, and shown,
   counted and summarized the same way.
2. **What is flagged:** the partner's turn just before the reply (as the learner *heard* it,
   so the cut-off part of an interrupted reply does not count) asks a direct question or makes
   an offer that needs an answer, and the reply neither answers, declines nor asks about it.
   This is a `correction`, the one category whose finding is about the exchange rather than
   the wording. Short, partial or implicit answers count (普通で。, ビールで。), and so do
   declining (ご飯は大丈夫です。) and asking back. Rhetorical questions and あいづち need no
   answer. Unclear cases are `uncertain`. The learner's choices and opinions are never judged.
3. **Evidence is checked by the server.** Each finding must copy the partner's question into
   `partner_question`, and verification withholds it unless that text (ignoring whitespace) is
   in the partner's preceding turn. A reply that does not follow a partner turn (the opening
   line) is `not_assessed`. The quote span covers the learner's whole reply. The suggested
   reply answers the question and keeps what the learner wanted to say.
4. **Storage:** `feedback_items.category` allows `responsiveness` and gains a nullable
   `partner_question` (migration 0012). Runs stored before this change have no responsiveness
   result; the API reports them as `not_assessed` ("Not checked."), so nothing is invented for
   old analyses. Analyses are not re-run automatically.
5. **Summary:** the prompt (session-summary-prompt-3) gets the unanswered question with each
   responsiveness finding. It may say the learner responded only where their next turn
   actually does, and it must say plainly where questions went unanswered.

Prompt versions: reply-analysis-prompt-3, session-summary-prompt-3.

## Consequences

- The conversation path is unchanged; this is part of the existing background analysis.
- The model judges answers from text, so it can be wrong. Verification only proves that the
  question it cites was really asked, not that the reply failed to answer it. Eval cases
  `resp-*` in `backend/evals/analysis_cases.json` (DRAFT, not native-reviewed) cover ignored
  questions, short and implicit answers, declining, asking back and turns with no question.
- The suggested reply has to invent an answer the learner never gave (for example, which
  spiciness they want). It shows one way to answer, not what the learner meant.
- If the conversation model asks an odd question, the learner is still flagged for not
  answering it. Ignoring a question remains a failed exchange, but the finding may feel unfair.
