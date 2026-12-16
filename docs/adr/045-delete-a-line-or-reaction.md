# ADR 045: Delete a narrated line or the partner's reaction

**Status:** Accepted (requested 2026-12-15) · **Date:** 2026-12-15 · **Amends:** ADR 014, 024, 035, 039,
043. **API:** `DELETE /sessions/{id}/scene/narrations` (`deleteNarration`), `DELETE /turns/{id}`
(`deleteReaction`). No migration.

## Context

- ADR 043 lets the learner delete or redo the partner's latest reply. Two other things the partner
  side produces could not be removed: the lines narrated after a reply (what the partner did, ADR 024,
  and outside events, ADR 014), and the partner's reaction to a learner action (ADR 035).
- A wrong line stays in the conversation and is told to the partner on every later reply, for
  example a five o'clock chime in an evening scene.
- The learner asked to be able to delete a partner action or reply.

## Decision

1. **Lines about what the partner did (`character`) and outside events (`event`)** have a delete
   button, anywhere in the conversation and in ended sessions too, asking once. Lines about moves and
   the learner's own actions (`move`, `direction`) do not: deleting the line would not undo the move or
   the action, and the record would then be misleading.
2. **A line is removed from every scene version of the session**, not only the latest. Regenerating
   or deleting a reply (ADR 016, 043) brings an earlier version back, which must not bring the line
   back. A consequence still to come that the line started (ADR 039) is closed with it, unless
   another line after the same reply remains.
3. **The partner's latest reaction** has a Delete button (no New reply: a reaction answers an action,
   not a line). Only the session's last turn, in an active session, once its audio is done. The client
   recognizes a reaction as a partner turn that answers no learner line and is not the opening turn,
   which the database guarantees (`turns` speaker check).
4. **Safe to repeat:** deleting a line that is gone changes nothing; a reaction already gone is a 404,
   which the client takes as done.

## Consequences

- Deleted lines and reactions cannot be brought back and are not in the export.
- Events are dealt by counting earlier events (ADR 014), so deleting one makes the next idea one that
  was already used in this session. Accepted.
- Earlier replies (not the latest) still cannot be deleted alone; going on from an earlier turn
  (ADR 044) removes everything after it.

## Revision 2026-12-15: every line, one at a time

- The learner asked to delete the outcome of any action too. Every narrated line now has a delete
  button: moves (`move`) and how the learner's own /do or /scene turned out (`direction`) as well.
  This replaces item 1's exception.
- Only the line goes. What it changed stays: where people are after a move, an order, a consequence
  that another line after the same reply also keeps open. To undo those, go on from an earlier turn
  (ADR 044).
- Several lines of one kind can follow one reply (two /do, two /poke). The client sends the line's
  `text`, and only that line is deleted; without `text` every line of that kind there goes, as
  before. Two lines with the same text after the same reply (two tosses, both heads) go together.
