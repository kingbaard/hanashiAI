# ADR 021: Close friend from the prompt

**Status:** Accepted (requested 2026-12-10) · **Date:** 2026-12-10 · **Amends:** ADR 007 (no prompt-only styles), ADR 020 (item 2)

## Context

Close friend was listed but needed an adapter. The partner also kept away from politics and other
subjects real friends talk about, which made the style sound like small talk with a stranger.

## Test

Gemma 4 12B on llama-server, 5 scripted conversations × 4 runs × 4 turns = 80 replies per row. Casual
markers are fixed patterns. "Avoided" is the same model's verdict on 48 replies about politics, society
and private life, so it is a rough comparison, not a measurement by a person.

| Prompt | Level | Casual marker | Avoided the subject |
|---|---|---|---|
| Standard style, casual | intermediate | 69% | 29% |
| One line | intermediate | 80% | 25% |
| Detailed, with examples | beginner + adapter | 90% | 15% |
| **Detailed, with examples** | **beginner** | **90%** | **8%** |
| **Detailed, with examples** | **intermediate** | **91%** | **6%** |

Phrases such as 難しい問題だね barely became rarer (33% to 27%); an opinion now usually follows them.

## Decision

1. **`close_friend` is prompt-only** like `business`, with its own role in place of the scenario's role and
   goal ("daily life and interests" narrowed the talk). The beginner adapter is off.
2. The partner has opinions and keeps them, but does not invent facts about news or real people, tell the
   learner how to vote, or put down groups of people.
3. **Adult subjects are allowed with this style only**, treated frankly; the partner never starts
   them.
4. **Never with or about anyone who is or may be under 18 or at school.** `domain/ages.py` looks for ages
   and school words in the scene, the partner, and everything said in the session (every transcript
   revision). On a hit the permission is not put in the prompt; a refusal rule is. A later "I'm 20" does not undo it.
5. Close friends know each other: "have never met" is rejected and not asked.

## Consequences

- The check matches words. It also fires on harmless ones (子供, 学校), which makes the partner more reserved for
  that session, and it can miss an unusual wording; the rule is therefore also in the prompt.
- There is no age verification. **Before anyone outside the project uses this, revisit items 3 and 4.**
- The adult wording was added after the test above and was only tried in a few live conversations.
- No Japanese speaker has reviewed the replies.
