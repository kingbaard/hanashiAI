# ADR 038: Context budgets and a thinking partner

**Status:** Accepted (requested 2026-12-15) · **Date:** 2026-12-15 · **PRD:** FR-002, FR-019o, FR-040 ·
**Amends:** TDD §5.3 (bounded history), ADR 010 (no thinking before a live reply, now a learner's
choice); API spec (`Preferences.partner_thinks`, `Me.partner_thinking_available`); migration
`0025_partner_thinks`

## Context

The learner reported two problems with long sessions:
- **The partner forgets.** It was sent only the last 20 turns (`conversation_history_turns=20`), about
  ten exchanges, while its whole prompt used about 1,400 of Gemma's 8,192 tokens.
- **No summary appears.** A 63-reply session's summary request was about 8,900 tokens, so
  llama-server refused it with HTTP 400. That is reported as a configuration error, which is not
  retried, and "Try again" failed the same way.

They also asked for an option to let the partner think before replying, for learners who do not mind
waiting.

## Decision

1. **Partner history is a character budget.**
   - Up to `CONVERSATION_HISTORY_CHARS` (default 5000, roughly 3000 Gemma tokens of Japanese) is
     sent, capped at `CONVERSATION_HISTORY_TURNS` (now 200).
   - Characters are counted, not tokens, because the providers differ and characters are cheap
     to count.
   - When old turns must go, the start moves to a block boundary of ten sequence numbers
     (`fit_history`). The start of the prompt then stays the same for about ten turns, so a
     server's prompt cache can be reused; a window sliding by one turn would change it on every
     reply.
   - If even the last block is too long, the oldest turns go one by one.
2. **The summary's input fits a budget** (`SUMMARY_INPUT_CHARS`, default 9000, compact JSON).
   - The model only writes prose. Counts and priorities are computed in code from every finding,
     so nothing counted is lost.
   - `fit_input` shrinks in this order:
     1. partner lines shortened to 60 characters;
     2. at most two, then one, then no findings per reply;
     3. partner lines dropped from the middle;
     4. last, learner replies from the middle, since they are what the summary cites.
   - The data says what was left out (`left_out_for_length`).
   - If the server still refuses (HTTP 400), the job tries once more at half the budget.
3. **A thinking partner is a preference.**
   - `Preferences.partner_thinks` is stored on the profile and read at every reply, so it applies
     from the next reply, mid-session included.
   - It is offered only when `CONVERSATION_THINKING_EFFORT` is set (`Me.partner_thinking_available`);
     the form shows it as unavailable otherwise.
   - A thinking request sends that effort instead of `CONVERSATION_REASONING_EFFORT`, with
     `CONVERSATION_THINKING_TOKENS` (2000) more `max_tokens` for the hidden reasoning (without them
     the reply is cut off) and `CONVERSATION_THINKING_TIMEOUT_SECONDS` (90, below the job lease).
   - The reasoning is never shown or stored. llama-server returns it apart from the reply, and any
     inline `<think>` block is already removed.
   - Only the partner's replies think. The scene manager and the analysis do not.

## Live check (Gemma 4 12B on llama-server, 2026-12-15)

- **Effort levels.** Probing with a one-line prompt, `low`, `medium` and `high` behaved alike: about
  350 reasoning tokens and 2.2 s, against 0.4 s without thinking. It is effectively on or off.
- **Memory.**
  - Three facts were told in the first three replies (the dog's name, a trip to Kyoto on Saturday,
    the sister's job), then 13 other exchanges, then three questions about them (turn 33 on).
  - With the old 20-turn window the partner answered all three with 「ごめん、忘れちゃった」 or
    「知らないな」.
  - With the budget it answered all three correctly (ポチ, 京都, 看護師).
- **Thinking in that session.** Whole round trips took 8.7–12.3 s with thinking against 3.4–5.1 s
  without. One thinking reply ran to three sentences, longer than the partner's rules ask. This is
  three replies, not a quality comparison: no claim is made that thinking replies are better.
- **Summary.** An 80-reply synthetic session (38,823 characters of data) was refused with HTTP 400.
  Fitted to 8,924 characters (partner lines shortened, 31 left out, every finding left out of the
  model's input) it was summarized in 4.9 s.

## Consequences

- Most sessions now fit whole in the partner's prompt; prompts are longer, but cache-friendly.
- Sessions longer than the budget still lose their oldest part. A running "memory" note of that part,
  written in the background, is the next step if it matters; it is not built.
- The budgets are estimates of tokens from characters, tuned for Gemma and Japanese. Another model or
  a smaller window may need other values; the summary's half-size retry is the safety net.
- Tests: `fit_history` (blocks, fallback, scene lines), the whole session reaching the partner and the
  budget applied (`tests/test_turn_pipeline.py`); `fit_input` and the half-size retry
  (`tests/test_session_summary.py`); the thinking request shape (`tests/test_openai_compatible.py`);
  the preference, its availability, the Origin check and the next reply's context
  (`tests/test_me.py`); the form (`tests/preferences.test.tsx`).
