# ADR 027: Group scenes (experimental)

**Status:** Experimental (requested 2026-12-11) · **Date:** 2026-12-11 · **Amends:** ADR 017 (`SessionSetup.group`), ADR 019 (a second voice)

## Context

Every conversation had one partner. The learner asked to try a scene with more people, without making it the
default.

## Decision

1. **Opt-in at setup:** "Bring a friend (experimental)" sets `setup.group`. Stored in the session's setup JSON; no
   migration.
2. **The friend** comes from the free-conversation persona pool, chosen by the session ID and never with the
   partner's name. In free conversation they are a friend of both; elsewhere the learner's friend who came along
   (so a restaurant has the waiter and the friend).
3. **One model writes both** (`conversation-17`): every line starts with the speaker's name and a full-width colon
   (「健太：…」), usually one speaker per reply and at most two short lines.
4. **Each line is spoken in its speaker's voice** (`app.domain.group`). The name is not read aloud; a sentence
   without a name continues the speaker before it, or the partner. The friend's voice is matched to their gender
   and age from the voices other than the partner's, and is not shown on the voice page.
5. The reply bubble is labelled "Group" and shows each line with its name. Everything else (feedback, scene
   manager, titles) reads the reply as text, names included.

## Test

Gemma 4 12B, live API and in the browser, two short conversations: the two kept apart and spoke in turn, with
their own opinions; in a restaurant the waiter stayed polite and the friend casual. The voice switch is covered by
an automated test with a fake voice; it was not listened to.

## Known limits

- The sidebar, narration and partner actions only know the partner; the friend is not in the voice choice.
- The friend's name is shown on their lines from the start.
- The model sometimes writes two lines for the same person, or has the friend order in a restaurant, which the
  scene manager may record as the learner's order.
- Not tried with dialect or business styles.

## Revision 2026-12-15 (ADR 048)

The second person can now be described and named, appears in the sidebar, can act and be poked,
and has a voice the learner chooses. The first known limit above no longer holds except for the
avatar and feeling.

## Revision 2026-12-16 (ADR 049)

Partners no longer share one reply: each has a prompt of its own and speaks in turns of its own,
and they may answer each other. The 「名前：…」 format above applies only to replies from before.
