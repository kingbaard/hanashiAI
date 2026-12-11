# ADR 018: The partner may speak first

**Status:** Accepted (requested 2026-12-10) · **Date:** 2026-12-10 · **Amends:** ADR 005 (a partner turn no longer always answers a learner turn); API spec (`SessionCreate.first_speaker`)

## Decision

1. **The learner chooses for every session** who speaks first. The default stays the learner.
2. **The opening line is a normal assistant turn** that answers nothing (`in_reply_to_turn_id` null),
   allowed only as turn 1 by a database constraint. It is created with the session and filled by a
   voice-lane job (`open_conversation`), so creating a session never waits for the model.
3. **It is written whole, then spoken** by the existing speech job. It is one or two short sentences,
   so streaming it sentence by sentence would gain little.
4. **No learner text is invented.** The model gets a stage direction in place of a learner message;
   it is not stored or shown. Feedback never sees it.
5. While the line is being written the learner cannot send a turn (409 `turn_in_progress`). If it
   fails they can retry it or simply begin. They can interrupt it like any reply.
6. The scene manager does not run after it: there is no exchange to record yet.

## Consequences

- The line plays when the session opens, and again if the learner leaves and returns before answering.
- A browser that blocks sound (for example after a reload) shows the text and the play button.
- Migration `0017_partner_opening` cannot be downgraded while sessions with an opening line exist.
