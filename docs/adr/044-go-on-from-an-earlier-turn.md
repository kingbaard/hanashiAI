# ADR 044: Edit an earlier turn and go on from there

**Status:** Accepted (requested 2026-12-15) · **Date:** 2026-12-15 · **Amends:** ADR 016 (only the
latest turn), ADR 043. **API:** `regenerateReply` takes `discard_later`. No migration.

## Context

- **Earlier turns could be corrected, but only for feedback.** Editing an earlier transcript
  updated its analysis; the conversation that followed still went on from the old words. ADR 016
  kept new replies to the latest turn, because replacing an earlier one means deleting what both
  said after it.
- **The learner asked** to edit an earlier part of the conversation and delete everything after it.

## Decision

1. **Offer, never by itself.** After the learner saves an edit to an earlier turn of an active
   session, and the partner's reply did not answer the new words, the turn offers "Go on from
   here" (naming how many later turns will be deleted) or "Keep the conversation". Keeping is the
   old behaviour: the edit only corrects the transcript and its feedback. The offer is shown once
   per edit, until the page is reloaded.
2. **Going on** is `regenerateReply` with `discard_later: true` and the `reply_id` the learner saw.
   In one transaction, with the session locked:
   - every turn after the edited one is deleted, with its revisions, chunks, feedback, scene
     versions, memory items and usage rows (database cascades), then its audio files;
   - saved study items keep the word and lose the link to the deleted turn;
   - the edited turn's reply goes as in ADR 043 and a new reply to the corrected words is
     generated, with only the turns before it as history.
3. **Safe to repeat.** A second request finds the turn pending, or `reply_id` no longer its reply,
   and changes nothing. It is refused (409 `turn_in_progress`) while any turn of the session is
   still being answered, and in a session that is not active.
4. **Works without a reply too:** an earlier turn whose reply was deleted (ADR 043) can go on from
   there, without `reply_id`.

## Consequences

- What was deleted cannot be brought back and is not in the export.
- The session title, if already written, is not updated. Grammar goals are worked out from the
  remaining transcripts when read, so they follow.
- Turn numbers continue from the edited turn (`sequence_no` is the next after the last remaining
  turn), so no gaps are visible.
- A background job for a deleted turn finds it gone and does nothing.
