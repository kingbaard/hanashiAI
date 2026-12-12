# ADR 028: Translating a partner reply on request

**Status:** Accepted (requested 2026-12-11) · **Date:** 2026-12-11 · **Amends:** PRD FR-015 (on-demand English clarification); API spec (`POST /turns/{turn_id}/translation`, `ReplyTranslation`)

## Context

A learner who does not understand a reply had no way to find out what it said, other than the dictionary one word
at a time.

## Decision

1. **An "English" button under every finished AI reply.** It asks `POST /turns/{turn_id}/translation`, then shows
   and hides the English under the reply.
2. **Made only on request, by the analysis model** (`reply-translation-prompt-1`, as quick as a title), with up to
   four lines before the reply as context. Never on the reply path: the reply is finished and spoken first.
3. **Kept with the reply** (`turns.ai_translation`, migration `0019_reply_translation`) together with the text it
   was made from, and reused while that text is unchanged. A regenerated reply is a new turn and has none.
4. Always English, even when the feedback language is Japanese.
5. Errors: 409 `not_translatable` (not a finished AI reply), 503 `translation_unavailable` (model failed; the
   button can be pressed again). The reply text is data in the prompt, not instructions.
6. Group replies (ADR 027) keep one line per speaker, names in romaji.

## Test

Gemma 4 12B through the live API: three replies (restaurant, group, work) translated in 1.4 to 2.2 s, again in
under 0.01 s from storage, faithfully in the developer's reading (お疲れ様です became "Good job", which is
debatable). Shown and hidden in the browser.

## Consequences

- On one local GPU, a translation asked for while a reply is being written waits behind it or delays it a little.
- The translation is not used by the feedback or the partner, and does not count as the learner's own work.
- Not recorded in the per-stage usage log yet.
