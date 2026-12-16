# ADR 047: Bolder partner actions; an adult-content setting, off by default

**Status:** Accepted · **Date:** 2026-12-15 · **Amends:** ADR 021, 024, 037, 039.
No API change, no migration. Setting: `ADULT_CONTENT` (default `false`). Prompt versions:
`action-prompt-6`, `poke-prompt-3`, `respond-prompt-3`.

## Context

- The partner's actions read as tame. The three prompts that write them (after a reply, ADR 024; on
  /poke, ADR 037; about the learner's /do, ADR 039) forbade any touch, and actions after a reply were
  limited to 15 characters and steered toward small gestures with objects.
- What the partner may say about adult subjects depended on the speaking style alone (ADR 021). A
  deployment should be able to rule such subjects out entirely, and that should be the default.

## Decision

1. **Touch and initiative, in every style.** The partner may touch the learner as this person would in
   this relationship (a nudge, taking their hand, a pat on the shoulder, a hug between people close
   enough), never to hurt them and nothing sexual. Actions after a reply may take the lead (lean in,
   pull the learner along, walk off in a huff) and run to 25 characters. Lines are written without
   naming the learner, since the server refuses lines with あなた or 客 (unchanged).
2. **`ADULT_CONTENT`, off by default.** Off, every style is told to brush off anything sexual, and
   partner actions follow item 1. The grader stack and `.env.example` state it off.
3. **On**, the close-friend style may treat adult subjects frankly (ADR 021) and the partner's actions
   may match the talk; the partner never starts it and stops when the learner says no or changes the
   subject. The server decides (`scenes.adult_actions`), never the model or the learner: only with the
   setting on, only for that style, and only if nothing in the setup, the partner, the places, or any
   transcript revision or reply of the session suggests anyone is under 18 (`domain/ages.py`, as for
   replies). Once a minor is suggested it stays off.
4. Events (ADR 014) and the outcome of the learner's own /do (ADR 034) are unchanged.

## Evidence

Replayed 9 saved moments (charged, calm, restaurant staff, small talk) on Gemma 4 12B, 8 times each per
prompt (a local script, not in the repo). With the default setting, partners leaned on the learner's
shoulder, took their hand or leaned in, and no line was sexual; restaurant staff still just showed the
menu.

## Consequences

- Fewer small, forgettable gestures; more physical presence.
- The defaults are safe for anyone running the project; adult subjects need an explicit setting, and
  even then no age verification exists.
- Tests: `tests/test_bolder_actions.py` (prompts per kind; the switch by setting, by style and after a
  minor is mentioned, on /poke and in the scene job) and `tests/test_speaking_styles.py` (the default
  is off; with it off no style plays along). They use fakes; only the replay shows what the model does.

## Revision 2026-12-16: wording kept out of the repository

The wording the setting adds (to the close-friend style and to the partner's actions) is no longer
in the code. It is read from a local JSON file that git ignores (`ADULT_CONTENT_FILE`, default
`backend/app/prompts/adult_content.local.json`; `app/prompts/local_wording.py`). Without that file
the setting acts as off, whatever `ADULT_CONTENT` says, so a fresh clone behaves like the default.
Tests use stand-in wording.
