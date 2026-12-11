# ADR 023: The learner decides whether the characters go somewhere

**Status:** Accepted (requested 2026-12-10) · **Date:** 2026-12-10 · **Amends:** ADR 022 (how moves are recorded)

## Decision

1. When one of the two suggests going somewhere together now, the scene manager makes an **offer**. The page
   asks "Would you like to go there?" with **Go there** and **Stay here**. Nobody moves before the learner decides.
2. **Going** moves both, and adds a line such as 「公園に移動しました。」 to the conversation, which the partner
   is told too. **Staying** is remembered, and the partner is told to accept it.
3. The microphone stays on. The learner can also answer in words, or talk on; then the offer lapses.
4. **The server enforces "ask first":** the model must say whether the characters are already there or only agreed to go,
   and "agreed to go" becomes an offer. Trips for later are rejected. If the words show that they have already
   arrived (「着きましたね」), the setting changes without asking, as before.
5. **Places are a separate, short request** (`moves-prompt-1`) after the record of orders and objectives. In one
   request the model missed more objectives (6 of 9 instead of 8 or 9).
6. No offers or moves in restaurant sessions: the staff cannot come along.
7. The answer (`POST /sessions/{id}/scene/move`) is added to the scene version that made the offer, under the
   session lock. A manager run in progress applies its result on top of it, so the answer is not lost.

## Test

Gemma 4 12B on llama-server, `scripts/eval_scene_manager.py`, one run, developer-written draft cases:
51 of 54 fully right; orders 54/54, objectives 9/9, settings 30/30, offers 29/30. The wrong offer asks about a
shrine the partner only recommended. The other two misses are about ending the conversation and also occur
with the earlier prompt. The wording was adjusted while looking at these cases, so expect less on new ones.

## Consequences

- The question appears about a second after the reply, because the reply never waits for the manager.
- The partner's opening line (ADR 018) is not checked for suggestions.
