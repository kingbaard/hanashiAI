# ADR 014: The scene manager can make something happen

**Status:** Accepted (requested 2026-12-10) · **Date:** 2026-12-10 · **Amended by:** [ADR 024](024-partner-actions.md) (partner actions are not from the list), [ADR 025](025-scene-lines-in-english.md) (English for beginners) · **Amends:** ADR 009 (the manager "never speaks to the learner"); PRD §4.1 (adds FR-019); TDD §5.4; API spec (`SessionScene.narrations`, `NarrationOut`); prompts `narration-prompt-1` (new), `conversation-8`, `reply-analysis-prompt-6`

## Context

Nothing happens in a role-play except talk. The manager already reads every exchange and keeps
the scene, so it can also decide that it starts raining or that the waiter drops a spoon. That
gives the learner something unplanned to react to.

## Decision

1. **A separate request with its own tool, `narrate(text)`.** After recording the exchange, the
   same job may ask the manager for one line: what the partner's character does, or an outside
   event. The bookkeeping prompt is unchanged. The manager still does not talk *to* the learner.
2. **The app decides how often and what about; the model decides the wording and whether it
   fits.** The request is made only after `SCENE_NARRATION_MIN_REPLIES` AI replies (default 3,
   0 = off) since the start or the last line, and never once the partner has wrapped up. Each
   session deals ideas in its own order from a list per scenario (`app/domain/happenings.py`),
   so nothing repeats until the list is used up. The model may answer `nothing_happens`; the next
   reply then tries again.
3. **The learner is never narrated.** The prompt says so, and the server rejects text that
   mentions the learner or a customer (another customer is fine), contains dialogue or Latin
   letters, is longer than one short sentence, or repeats an earlier line. This is a word check:
   it cannot catch a sentence about the learner that does not name them.
4. **Never out of order.** If the learner has spoken again before the manager finishes, the line is
   dropped. A failed narration request is also only dropped. The record is stored either way.
5. **Shown, not spoken.** It is a centred line after the reply it followed, read by screen
   readers. It has furigana when the learner has that on (added 2026-12-10), but no word lookup yet.
6. **Both models are told.** The partner gets it as a system note at that point in the history.
   Reply analysis gets `just_happened`, so that reacting to the event is not marked as ignoring
   the partner; the rule is added only after a line.

## What was tried (Gemma 4 12B, the 24 scene cases, 2026-12-10)

| Version | Lines | What they were |
|---|---|---|
| `narrate` offered with the bookkeeping tools | 1 in 48 | also changed which objectives were judged right |
| Separate request, free choice | 14 of 24 | half were the waiter taking notes |
| Same, kind picked by the app, "something noticeable" | 13 of 24 twice | thunder and large pots |
| **Ideas dealt by the app** | 20 and 19 of 24 | varied: a cat, rain, a phone, a new poster |

The lines were read by the AI assistant that wrote the prompt, not by a native speaker. The
narration request took about 0.3 s. The record check stayed at 22 of 24.

## Consequences

- No migration: lines are part of the versioned scene state, so the export includes them.
- No added wait for replies. The manager's run is about 0.3 s longer when it asks
  for a line, which also delays the scene card by that much.
- A narrated event does not change the record: 「ラーメンが届く」 does not move the stage.
- The wording is model output, not reviewed by a native speaker.
- In 8 hand-written exchanges the partner reacted sensibly. Feedback accepted 3 of 4 reactions to
  an event (without the note, none). **Known miss:** reacting to the event instead of
  answering a direct question (「ご注文はお決まりですか」→「あ、猫がいますね。」) is still marked as not
  answering; a stricter rule did not change it.
