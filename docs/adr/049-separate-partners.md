# ADR 049: Two partners speak for themselves

**Status:** Accepted (requested 2026-12-16) · **Date:** 2026-12-16 · **Supersedes:** the one-reply
format of ADR 027. **Amends:** ADR 034, 037, 043, 046, 048.
**Migration:** 0029 (`turns.by_second`; reaction cause `partner`). **API:** `Turn.by_second`;
`GET /turns/{id}/next` (`getNextPartnerLine`). **Setting:** `PARTNER_EXCHANGES` (default 2).

## Context

In a group scene one model call wrote both partners' lines into one reply, 「名前：…」 per line
(ADR 027). The learner found two people in one bubble confusing and asked for each partner to have
their own prompt and their own lines, and for the partners to choose whether to answer each other.

## Decision

1. **A prompt each.** Each partner is prompted as themselves (`persona`), with the other as a
   third person (`companion`; `as_second` when the second partner speaks). The second partner has
   a role of their own, never the scenario's (they are not the restaurant staff). Their own lines
   are their own turns in the history. The learner's lines and the other partner's come to them
   as user messages marked `[Learner]` and `[name]`; consecutive ones are joined into one message.
   Any name or mark the model still puts before its line, or another speaker's line it goes on to
   write, is removed (`own_line`).
2. **Turns of their own.** Each line is a turn with `by_second`, shown in its own bubble under
   the speaker's name and spoken in their voice.
3. **Who answers.** The partner the learner names (name or reading) answers; with both or neither
   named, whoever spoke last. After a /poke, the one who acted speaks (ADR 048); after a /do, the
   one the action names, else whoever spoke last.
4. **They may answer each other.** After any partner line (reply, reaction, opening), a job on
   the voice lane (`partner_chime`) asks the other partner whether to answer it. They may speak to
   the other, the learner, or both, or let it pass (`（待つ）`, as with reactions, ADR 034). A line
   gives the first partner the same chance, up to `PARTNER_EXCHANGES` lines in a row; then it is
   the learner's turn. Nothing is added if the learner said or did anything meanwhile. The reply
   path never waits for this.
5. **The page follows.** After a partner line the page asks `GET /turns/{id}/next` (`thinking`,
   `turn` or `none`). It follows the new line like a reaction once the line before has finished
   playing.
6. **Redo and delete.** A new or deleted reply (ADR 043) takes the partners' answers to it along.
   The latest such answer can be deleted or made again like a reaction (ADR 045, 046); made again,
   the same partner answers the same line.
7. The second partner always gets the default content line (ADR 021, 047); a speaking style's
   choice applies to the session's partner.

## Revision 2026-12-16: who a line was said to

In use, one partner often took the other's words to the learner as said to them: thanking for a
drink handed to the learner, answering 「椅子、座る？」 meant for the learner. Each saw only who
spoke, not to whom. Now a line the server knows was said to the learner (a reply, an opening, a
reaction to a /do or /poke) is marked `[name to the learner]`. When the other partner considers
answering such a line, they are told so: a question in it is the learner's to answer, and what is
offered is offered to the learner, but they may still join in. Partners' lines to each other stay
`[name]`, since they may speak to either.

Replayed on Gemma 4 12B from a real session (a scratch probe, not kept; 6 tries per moment), the
drink went from 6/6 taken to 1/6. The chair question and 「変なこと考えてる？」 were no longer answered as the
partner's own. A first wording made them keep quiet after nearly every line to the learner (one
moment 6/6 silent). The final wording drops "let it pass when it is the learner's turn" and says
joining in is welcome; they joined in 17 of 30 times.

A reproducible version is `docs/pa3/injections/partners_whom.py` (three offers to the learner,
20 runs each, marks off and on; log and hand labels in `docs/pa3/evidence/injection4-*`): the
second partner took the offer as hers in 13 of 60 runs without the marks and 1 of 60 with them,
but also spoke less (42 to 29 of 60). Eval case E17 checks that the marks reach the other partner.

## Consequences

- Up to three model calls after a learner line instead of one, but only the first is on the
  reply path. The others run while the reply plays.
- Old group sessions keep their combined replies; they are still split by name for speech.
- The scene manager still runs once per learner line, after the reply.

## Test

Automated: `tests/test_group_scene.py` (prompts, marks, who answers, the exchange and its limit,
the learner speaking first, a new reply), `tests/test_second_partner.py` (/poke), and the
frontend test of the second partner's bubble. Live check: see the handoff for this change.
