# ADR 016: A new reply after a corrected transcript

**Status:** Accepted (requested 2026-12-10) · **Date:** 2026-12-10 · **Amends:** ADR 005 and AGENTS.md ("immutable" AI replies: a reply is still never changed, but the learner can discard the latest one); API spec (`regenerateReply`, `Turn.answered_text`); TDD §5

## Context

Speech recognition mishears. The learner could correct the transcript, and the feedback followed
the correction, but the partner's reply still answered the misheard words.

## Decision

1. **Offer, never replace by itself.** After a correction the turn shows "Get a new reply" and "Keep
   this one". Keeping is remembered for that correction until the page is reloaded.
2. **Only when the words differ** from what the reply answered. Each reply stores the revision it
   answered, so confirming, or reverting to the answered text, offers nothing.
3. **Only the latest turn** of an active session. Replacing an earlier reply would mean deleting what
   both said afterwards.
4. **The old reply is deleted**, with its audio and the scene version recorded after it (order,
   objectives, narration, wrap-up), so a misheard order does not stay on the bill. The new reply is
   a new turn with a new ID, made by the same streamed job as any reply.
5. **Safe to repeat.** A second request finds the turn pending, or a reply that already fits. The
   request names the revision it saw (409 if it changed) and is refused while the old reply's job
   is still finishing.

## Consequences

- The old reply cannot be brought back and is not in the export. If generating the new one fails,
  the turn shows the usual error with Retry.
- The session title, if already written, is not updated.
