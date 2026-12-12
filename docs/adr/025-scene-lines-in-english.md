# ADR 025: Scene lines in English for beginners

**Status:** Accepted (requested 2026-12-11) · **Date:** 2026-12-11 · **Amends:** ADR 014, ADR 024

## Context

Narrated lines (events, partner actions, moves) are Japanese only. Beginners may not understand them, and
they are not what is being practised: they only set the scene.

## Decision

1. The scene manager gives each event and action in English too (`en`, `narration-prompt-4`,
   `action-prompt-2`), a faithful translation in the same tool call. A move's English is made by the server
   from the place's English name.
2. The server keeps `en` only if it is one short line of plain ASCII text, and replaces "the learner" (or "the
   customer", "the user") with "you". Otherwise the line stays, without English.
3. `NarrationOut.en` is optional; older lines have none and always show in Japanese.
4. In beginner sessions with at least one line, a **Scene in English** switch sits next to Furigana. It is off by
   default and is remembered in the browser. The partner and the feedback are still told the Japanese line.

## Test

Gemma 4 12B, 16 hand-written exchanges twice: the Japanese actions were as varied as without English (26 of 32
different), and the English matched them, apart from two that said "the learner" (now replaced) and one that
added a detail ("the learner's bags"). Not reviewed by anyone else.

## Consequences

- One request still makes the line; it is a few tokens longer.
- Intermediate and advanced sessions don't show the switch; the English is stored for them too.
