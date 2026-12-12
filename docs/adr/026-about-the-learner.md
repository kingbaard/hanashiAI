# ADR 026: The learner's name and background

**Status:** Accepted (requested 2026-12-11) · **Date:** 2026-12-11 · **Amends:** ADR 017 (two more setup fields); API spec (`SessionSetup.learner_name`, `SessionSetup.learner`)

## Context

The learner could describe the situation and the partner, but not themselves. A friend who doesn't know your name
or job is not much of a friend.

## Decision

1. **Two optional setup fields:** `learner_name` (up to 20 characters) and `learner` (up to 300), with the same
   cleaning as ADR 017. They are stored in the session's `setup` JSON, so no migration is needed.
2. **Only a partner who knows the learner is told** (friend or colleague, as `relationship()` decides). In a first
   test a stranger who was told used the learner's name and job before hearing them, so a stranger hears none of it
   and learns it only from what the learner says.
3. Partners who are told get it quoted, as fiction that cannot change the rules (ADR 017). A description that
   suggests someone under 18 turns on the same block as the other descriptions (`domain/ages.py`).
4. **The feedback is told too** (`about_the_learner`, `reply-analysis-prompt-9`), so that what the learner says
   about themselves is not questioned.
5. **The form has an "About you" section** for every scenario. It is remembered in the browser (`localStorage`),
   not on the server, so it fills itself in next time. The scene ideas and Clear leave it alone.

## Test

Gemma 4 12B, live API, one name and background, three turns each: as friends the partner used the name and
mentioned night shifts unprompted; as strangers (after the change) the partner asked what the learner does and
used the name only after hearing it.

## Consequences

- The text reaches the configured model providers, like everything else the learner types.
- The scene manager and objectives are not told: they are about the scene, not the learner.
