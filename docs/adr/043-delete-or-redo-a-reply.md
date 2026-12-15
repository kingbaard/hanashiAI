# ADR 043: Delete the partner's reply, or ask for another

**Status:** Accepted (requested 2026-12-15) · **Date:** 2026-12-15 · **Amends:** ADR 016 (a new
reply only after a correction), ADR 041 (memory of a replaced reply). **API:** `regenerateReply`
takes an optional `reply_id`; new `DELETE /turns/{turn_id}/reply` (`deleteReply`). No migration.

## Context

- **A reply can be unhelpful without any mishearing.** The partner may misunderstand, break
  character, go off topic or say something the learner would rather not keep. ADR 016 offered a
  new reply only after the learner corrected the transcript.
- **The learner asked** for a way to delete the partner's reply or regenerate it.
- **A found bug.** Memory (ADR 041) stores the exchange, quoting the reply. Its embedding job is
  keyed per learner revision, so after a regenerated reply the new embed request was dropped as a
  duplicate, and memory kept quoting the reply that had been replaced.

## Decision

1. **Two buttons on the partner's latest finished reply**, in an active session, while nothing is
   pending: "New reply" and "Delete". Delete asks once, with focus on "Keep it".
2. **Only the latest reply**, for the reason in ADR 016: replacing an earlier one would mean
   deleting what both said after it. The partner's opening line is not covered.
3. **New reply** is `regenerateReply` with `reply_id`: the same path as ADR 016 (old reply, audio,
   the scene version recorded after it deleted; a new streamed reply with a new id), without the
   requirement that the text changed. If `reply_id` is no longer the turn's reply, nothing
   changes, so a repeated click or a retried request never replaces twice.
4. **Delete** removes the same things and leaves the learner's turn unanswered. The conversation
   goes on from there: the next line is answered with the unanswered line in its history, and its
   feedback does not assess responsiveness (the line before it is not the partner's). Repeating is
   safe in the same way.
5. **Memory follows.** Both drop the turn's memory items at once, so a deleted reply is never
   recalled. After a delete the embedding job runs again (the learner's line alone); after a new
   reply it runs again once that reply is done, so the exchange quotes the new reply. This fixes
   the bug above for ADR 016's regeneration too.

## Consequences

- A deleted or replaced reply cannot be brought back and is not in the export.
- The session title, if already written from the old reply, is not updated (as in ADR 016).
- **Rare race, accepted:** if the embedding job is running at the moment of a delete, it may still
  write the exchange it read just before. The next edit or reply rewrites it.
