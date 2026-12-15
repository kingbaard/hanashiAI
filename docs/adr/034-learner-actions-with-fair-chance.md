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

## Revision 2026-12-14: the partner's luck too, and the server chooses the outcome

**The partner may do things luck decides.** When the scene manager shows what the partner does
(ADR 024), it now also gets the server's draws: if the partner's line leads to a coin toss, dice, a
throw or the like, the action line may say how it turns out (up to 30 characters), from the draws.
The partner is told the outcome with their next reply, as with any action. The draws are stored with
the call.

**The model no longer sees the percent.** A live check of partner actions showed the flaw in decision
3: shown the drawn percent, Gemma set its odds equal to it every time (odds 72 at 72, 21 at 21, 19 at
19), so every throw went in. Now, for an attempt with odds, the model writes the line both ways (`text`/
`en` if it succeeds, `text_if_fails`/`en_if_fails` if not) with its honest odds, never seeing the
percent; `settle_luck` picks the line (percent ≤ odds). Coins and dice are still shown and used as
drawn. A missing failure line is asked for once more; then `/do` fails with 503 and a partner action
is left out. Odds outside 1–99 mean nothing was left to luck. (`act-prompt-3`, `action-prompt-4`.)

**Live check after the change (Gemma 4 12B):**
- **Partner, 18 cases:** 6 situations × 3. Coin tosses all used the drawn side. A throw at a bin, with
  odds 70, went in at percent 32 and missed at 97 and 77. Dice showed the drawn face, but the model
  twice gave dice odds too, so the "fails" line had no number. Fortune slips and running for the bus
  were acted without an outcome, which is fine. Ordinary lines kept plain body language. No case
  needed the retry.
- **`/do`, 7 actions:** a claw machine, odds 10, missed at 19, 85, 95 and 83. A far throw of a can was
  not treated as luck (no odds) and succeeded: the server cannot make the model call something luck.

**Limits:**
- Whether something is down to luck is the model's call.
- The odds are its judgement.
- The fail lines are model Japanese; one read oddly (「ゴミを外します。」).

## Revision 2026-12-15: misdeeds are moves in the story, not refusals

The learner tried to steal a wallet and `/do` refused. The prompt told the referee to refuse an action
that "would hurt someone", and Gemma added its own caution ("illegal and goes against the role-play's
safety guidelines"). Reproduced on 2026-12-15, 7 of 8 misdeeds were refused: pickpocketing on a train
three ways, a waiter's wallet, the till, walking out without paying, and 1000 yen from a friend's
wallet. Only hiding a friend's phone as a prank went through.

**Changes (`act-prompt-4`):**
- The referee is told that this is fiction for practice, and that the learner may try wrong, rude or
  unwise things: stealing, lying, running off without paying, a prank, a fight.
- These have consequences instead. Anything others could notice is an attempt with honest odds of
  being caught, and the people there react.
- `cannot_do` is only for what is impossible here: something or someone absent, or something no one
  could do.
- "Succeeding" now always means the learner gets what they tried for. In the first run after the
  change, the model gave the odds of being *caught* and wrote the capture as the success line. The
  server then picked "success" and showed a capture.

**Live check after the change (Gemma 4 12B):**
- **Through the app:** all 8 misdeeds went through, and flying out of a window was still refused as
  impossible.
- **Calling the referee directly** (12 thefts: a train, a ramen shop's till, a friend's wallet):
  - Odds were 10–30 for the train and the till, and 70 for a friend's wallet left on a table.
  - 10 of 12 lines matched the server's draw.
  - The 2 others were "failed" lines that read like the learner got away. The model's failure line
    is not checked.

## Consequences

- Luck is fair where the server can check it; plausibility (whether a dragon is in the bag) is still the model's
  call and can vary.
- No new table or job; one extra model call only when the first answer is unfair, plus one partner call per
  /do for the react-or-wait choice (it waits on the request, about 0.5 s).
