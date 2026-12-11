# ADR 024: The partner's actions come from what they say

**Status:** Accepted (requested 2026-12-10) · **Date:** 2026-12-10 · **Amends:** ADR 014 (partner actions were dealt from a list)

## Context

Narrated lines came from 11 or 12 ideas per scenario, about half of them things the partner did. They repeated
between sessions and had nothing to do with what the partner was saying.

## Decision

1. **The partner's actions are no longer dealt.** A separate manager request (`action-prompt-1`) reads the latest
   exchange and says what the partner visibly does while saying that line, or that they only talk. Earlier actions
   are given so that they vary.
2. **They are shown in the same place as events,** as a line after the reply. At most one line per reply.
3. **The app decides how often.** An event is due after 3 replies without one (`SCENE_NARRATION_MIN_REPLIES`, as
   before). Otherwise an action may follow after 2 replies without any line (`SCENE_ACTION_MIN_REPLIES`, 0 = off).
4. **The server adds who does it,** as the learner knows them: the name once known, 店員さん in a restaurant, nothing for
   another stranger. The checks of ADR 014 apply (never the learner, no dialogue, one short sentence, no repeats).
5. No actions when the two are apart, for example on the phone, or when an offer or the end is on screen.
6. **Outside events still come from a list,** now 16 per scenario: with a free choice the model narrated thunder
   nearly every time (ADR 014).
7. The partner is told what they did (`conversation-15`), and so is the feedback (`reply-analysis-prompt-8`).

## Test

Gemma 4 12B, 16 hand-written lines, each run twice with the final wording: 32 actions, 24 different, all
fitting the line in the developer's reading. Not reviewed by a Japanese speaker.

## Consequences

- Replies do not wait. The scene job makes one more short request when an action is due, and a line that comes
  after the learner has spoken again is dropped, as before.
- An action does not change the record: 「店員さんが水を置きます。」 orders nothing.
