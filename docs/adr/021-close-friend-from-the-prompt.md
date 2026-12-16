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
3. **Adult subjects are a deployment setting, off by default** (`ADULT_CONTENT`, ADR 047). Off, no
   style takes up anything sexual: the partner brushes it off and changes the subject. On, this style
   may also treat adult subjects frankly; the partner never starts them.
4. **Never with or about anyone who is or may be under 18 or at school**, whatever the setting.
   `domain/ages.py` looks for ages and school words in the scene, the partner, and everything said in
   the session (every transcript revision). On a hit a refusal rule is put in the prompt. A later
   "I'm 20" does not undo it.
5. Close friends know each other: "have never met" is rejected and not asked.

## Consequences

- The check matches words. It also fires on harmless ones (子供, 学校), which makes the partner more reserved for
  that session, and it can miss an unusual wording; the rule is therefore also in the prompt.
- There is no age verification, which is one reason adult subjects are off by default.
- No Japanese speaker has reviewed the replies.

## Revision 2026-12-15: adults are not taken for minors

The check fired on "student" in a partner persona described as "a university student". This happened in
13 of 67 local sessions, and that word caused every one of the 13. In each of them the close friend
was held to the under-18 rule for the whole session.

**The change:** `_ADULT_ONLY` blanks phrases that only describe adults, or an adult's own past, before
the check runs:
- university, graduate, exchange and similar students; 大学生, 院生, 留学生
- 子供の頃, "when I was a kid", "childhood"
- 幼なじみ
- adult lessons such as 料理教室
- "ten" followed by a unit ("ten minutes")

Real signals still count, also when they sit next to those phrases: an age under 18, 高校, 中学,
生徒, "high school", "classmates", and "students" on its own. Re-audit: 0 of 77 local sessions fire.
Tests cover both directions (`tests/test_speaking_styles.py`).
