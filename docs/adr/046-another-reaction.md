# ADR 046: Ask the partner to react again

**Status:** Accepted (requested 2026-12-15) · **Date:** 2026-12-15 · **Amends:** ADR 034, 035, 037, 045.
**API:** `POST /turns/{id}/reaction/regenerate` (`regenerateReaction`). **Migration:** 0027
(`turns.reaction_cause`).

## Context

- The partner's latest reply can be made again (ADR 043), but its reaction to a learner action
  (ADR 035) could only be deleted (ADR 045).
- A reaction is made in one of three ways, with different instructions to the partner: after the
  learner's /do (ADR 034), when the partner acts on it at once (ADR 039), or after a /poke (ADR 037).
  The turn did not record which, and it cannot be told reliably from the narrated lines: a /poke just
  after a /do leaves the same lines as the partner acting on the /do.
- The learner asked for reactions to be regenerated as well.

## Decision

1. **Record the cause.** Each new reaction stores `reaction_cause`: `action`, `response` or `poke`
   (checked by the database). Reactions made before migration 0027 have none and are made again as
   after a plain /do.
2. **"New reply" on the latest reaction**, next to Delete: the old reaction is deleted first (as
   ADR 045), so the partner does not see it while deciding again, then the partner is asked again
   the same way. The outcome of the action itself stays.
3. **The partner may choose to wait again.** It is asked once more; if it still waits, there is no
   reaction, and the learner is told "Waits for you this time." and goes on.
4. **Same limits as deleting:** only the session's last turn, in an active session, once its audio is
   done. A repeated request finds the old reaction gone (404) and does nothing.

## Consequences

- The old reaction cannot be brought back, even if the partner then waits.
- The request waits for the partner's new line (one or two model calls), as /do does.
