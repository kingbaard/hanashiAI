# ADR 037: Nudging the partner (/poke)

**Status:** Accepted (requested 2026-12-14) · **Date:** 2026-12-14 · **PRD:** FR-019n · **Amends:**
ADR 024 (partner actions: `action-prompt-5`), ADR 029 (a new command), ADR 034 (the reaction);
API spec (`POST /sessions/{id}/scene/poke`). No migration.

## Context

The learner wanted "a general /poke command that will have them do something appropriate to the
situation". They also noticed that the partner sometimes says they will do something, and then
nothing happens.

## Decision

1. **`/poke`**, also in the Actions menu as "Nudge your partner", takes no text. `POST
   /sessions/{id}/scene/poke` asks the scene manager for one partner action after the latest reply.
   - It has its own prompt (`poke-prompt-1`). The model is offered only `act`, with `tool_choice:
     "required"`.
   - First choice is anything the partner said they would do that `earlier_actions` do not show done.
   - Otherwise it is something done with the hands that fits the person, the place and the moment:
     take out, show or offer something, start a task, try something. A look, a smile or a nod does
     not count.
2. **Luck** works as for `/do` (ADR 034): coins and dice come from the server's draw. For other
   attempts the model gives odds and both lines, and the server picks one. The draws are stored with
   the call.
3. **Checks.** The action goes through the same checks as the background partner actions: no speech,
   nothing done to the learner, no repeats. A refused action is asked for once more with the reason.
   After that the request returns 409 `cannot_direct`, and nothing is shown. A learner's poke may add
   a second action after the same reply; the background job still adds at most one.
4. **Then the partner may speak.** `turns.react(..., poked=True)` uses a note saying the partner did it
   "of your own accord; nobody asked or hurried you". With the learner's nudge in the note, they
   answered 「ちょっと、急かさないでよ」. They may also choose to stay silent.
5. **Following through without a poke.** The background partner action (ADR 024) may now show what
   the reply says they are doing right now: 「お茶、入れるね。」 can become 「お茶を入れます。」.

## Live check (Gemma 4 12B, 2026-12-14)

Four sessions, two pokes each. Partner lines are abbreviated.

- **Friend's house.** The partner had said 「冷蔵庫にあるやつ、全部持ってきていい？」. Poke 1: brings beer and
  juice, and asks which one. Poke 2: brings out a glass.
- **Picnic.** The partner had said 「お弁当、もう食べる？」. Poke 1: takes the lunch box out of the bag, and
  says 「見て、これ。」. Poke 2: pours tea.
- **Arcade.** Poke 1: points at a rhythm game. Poke 2: takes out money for it.
- **Restaurant.** Poke 1: hands over the menu. Poke 2: writes down the order, although no order had
  been given. That one does not fit.

Before the separate prompt and `tool_choice`, the results were worse:
- 3 of 16 pokes failed with no call or a repeat.
- In a bare park scene the partner only "looked up at the sky", in 12 of 12 tries.

With both, the same park case gave a water bottle, tea or a camera from a bag, in 12 of 12 tries.

## Consequences

- What counts as fitting is still the model's choice. An unfitting action (the order above) is not
  caught.
- A poke costs one or two scene-manager calls and one partner call. It never blocks the learner's own
  turn.
- Tests: `tests/test_poke.py` (prompts, wiring, a second poke, refusal after one retry, the Origin
  check) and `tests/scene.test.tsx` (the command in the panel). These use fakes. Only the live check
  above shows what the model does.

## Revision 2026-12-15: the mood first (poke-prompt-2)

- In flirting, teasing and embarrassed moments the partner often answered a /poke by sipping tea or
  coffee or taking out a phone, which broke the scene. The prompt asked for "something to do with
  their hands", gave 「お茶を入れます。」 as its example, and said nothing about the mood.
- The prompt now reads the mood first: in a charged moment the partner does what the feeling makes
  them do (turns away, hides their face, pulls back, grips what they hold) and no everyday habit;
  in a calm moment, as before.
- Checked by replaying 5 real moments where this happened, plus 2 calm moments, 10 times each on
  Gemma 4 12B (`sip_probe.py`, not in the repo). Drinking or another idle habit in the 3 charged
  moments: 26 of 30 before, 1 of 30 after. The calm moments still got small tasks and snacks. The
  partner-action prompt after each reply (ADR 024) was checked the same way and gave no drinking in
  50 runs, so it is unchanged.
