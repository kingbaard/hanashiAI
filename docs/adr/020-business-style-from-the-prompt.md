# ADR 020: Business Japanese from the prompt, without an adapter

**Status:** Accepted (requested 2026-12-10) · **Date:** 2026-12-10 · **Amends:** ADR 007 (no prompt-only styles), ADR 013 (which adapters a style uses)

## Context

Business was listed but "not set up yet", waiting for an adapter. Keigo is standard Japanese, which the
base model already knows, unlike a dialect. So the prompt was tried first.

## Test

Gemma 4 12B on llama-server, 5 scripted conversations (client visit, team, department head, colleague,
phone call) × 4 runs × 4 turns = 80 replies per row. Counted with fixed patterns, not judged by a person.

| Prompt | Level | Keigo | Set phrase | Casual slip |
|---|---|---|---|---|
| Standard style (today) | beginner + adapter | 29% | 12% | 4% |
| One line | beginner | 42% | 15% | 2% |
| Detailed, with examples | beginner + adapter | 61% | 34% | 0% |
| **Detailed, with examples** | **beginner** | **64%** | **48%** | **0%** |
| **Detailed, with examples** | **intermediate** | **65%** | **51%** | **0%** |

## Decision

1. **`business` is prompt-only** and always available. An adapter configured for it would still be used.
2. The dialects and `close_friend` keep ADR 007's rule: no adapter, not available. (ADR 021 later made
   `close_friend` prompt-only too.)
3. **The beginner adapter is off in business mode.** It removes set phrases; leaving it off raises
   harder words from 1.4 to 1.7 per reply, partly the business phrases themselves.
4. The prompt separates respectful from humble forms, colleagues from clients, and has three examples.

## Consequences

- The wording was adjusted slightly after the test (no お/ご on one's own things; lighter to juniors).
- No Japanese speaker has reviewed the replies. An adapter remains an option if mistakes show up.
