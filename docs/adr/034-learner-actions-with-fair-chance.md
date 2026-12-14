# ADR 034: The learner's own actions, with chance drawn by the server

**Status:** Accepted (requested 2026-12-11) · **Date:** 2026-12-11 · **PRD:** FR-019l · **Amends:** ADR 029 (a `/do` command beside `/scene`), ADR 018 (a partner line of its own may follow a /do); API spec (`POST /sessions/{id}/scene/act`, `SceneAction`, `SceneActResult`); migration `0023_partner_reactions`

## Context

The learner wanted to hand the result of an action to the system: "I flip a coin", and the system says how it
lands. `/scene` (ADR 029) changes the world but has no rule for luck, and a language model asked to pick "at
random" is not fair: it favours some outcomes and tends to let the learner succeed.

## Decision

1. **`/do <what you do>`**, and "Do something…" in the Actions menu, calls `POST /sessions/{id}/scene/act`
   `{action}`. It reuses the `/scene` path (`scenes.direct` with `acting=True`): one narration line of kind
   `direction` after the latest reply, a move with `set_setting` if the action goes somewhere, `cannot_do` →
   409 `cannot_direct` with the reason, the partner noticing the line in their next reply. No migration.
2. **The server draws the luck.** For each action it draws with `secrets`: a coin (表/裏), two dice and a
   percent from 1 to 100 (`draw_chance`). The act prompt (`act-prompt-2`) says to take coins and dice from these,
   and, for any other attempt luck decides, to state `odds` (times in 100) and `succeeds`.
3. **The server checks it.** `luck_problem`: with odds stated, the attempt must succeed exactly when the drawn
   percent ≤ odds. A wrong outcome is sent back once with the reason; if it is wrong again the request fails with
   503 rather than show an unfair result. The odds themselves are the model's judgement and are not checked.
   Coin and die faces in the line are not parsed; the live run below found them right.
4. **The learner chooses what to try, not how it turns out.** The line describes what they do and the outcome,
   never their words or feelings. An action is data, not an instruction to the model.
5. **Results may repeat.** Two tosses can both land heads, so an act's line may repeat an earlier one
   (`repeat_ok`); the "already narrated" check stays for everything else.
6. The draws and the action are kept in the scene record's calls (`learner_action`), so outcomes can be checked
   against them later.
7. **The partner decides whether to react** (added 2026-12-14). After the outcome is recorded, the same request
   asks the conversation model, as the partner (with history and the outcome as a scene note), either to say
   one short line now or to write `（待つ）` and let the learner speak (`conversation-19`). A line becomes a
   partner turn of its own, `turns.reaction` (migration `0023_partner_reactions`), answering no learner turn,
   spoken by the usual speech job; the response gives its `reaction_turn_id` and the browser plays it like the
   opening line. Nothing is added if anything else happened meanwhile or the model fails. The scene manager
   does not run after a reaction; the next exchange covers it.

## Live check (Gemma 4 12B via llama-server, 2026-12-11)

Two sessions, 17 actions. Every luck outcome matched the stored draw: coins (5), dice (2 throws; for two dice it
gave the sum), a claw machine failing at percent 26 and winning at 9, a far throw missing at 99. Each answer took
about 0.4–1 s (2–3 s for the first). Refusals were sensible but not consistent: a claw machine was refused once in
a café and allowed the next time; "I pull out a dragon from my bag" was refused in one session and allowed in the
other. The fake scene manager in CI proves the wiring and the check, not the model's refereeing.

### Partner reactions (Gemma 4 12B, 2026-12-14)

Two sessions (free conversation, restaurant), 12 actions each run. With the first wording the partner reacted
only to tripping; the waiter let spilled water pass until the next reply. With the final wording ("speaks up
at once when it concerns them or needs a response … small private things they let pass") it reacted to tripping
(both scenes) and the spill, and waited after a coin toss, checking a phone, waving outside, a yawn and sitting
down. The whole /do took 0.8–1.8 s (3–4.6 s for the first, model warm-up). The fake partner in CI waits by
default; tests set its line.

## Consequences

- Luck is fair where the server can check it; plausibility (whether a dragon is in the bag) is still the model's
  call and can vary.
- No new table or job; one extra model call only when the first answer is unfair, plus one partner call per
  /do for the react-or-wait choice (it waits on the request, about 0.5 s).
