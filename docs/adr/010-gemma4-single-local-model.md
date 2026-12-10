# ADR 010: Gemma 4 12B as the single local model for every LLM role

**Status:** Accepted · **Date:** 2026-12-07 · **Amends:** ADR 003 (conversation model), ADR 009 (scene-manager model), IMPLEMENTATION_PLAN M9 decision (analysis model, thinking on); settings (`CONVERSATION_REASONING_EFFORT`, `ANALYSIS_SUMMARY_REASONING_EFFORT`)

## Context

The demo ran two local models on one RTX 5070 Ti (16 GB):
- **Conversation and scene manager:** `qwen2.5:7b-instruct`.
- **Analysis, summaries and titles:** `qwen3.5-9b-ctx8k`, with thinking on.

Three problems:

1. **Stray words in replies.** The partner wrote English or Chinese fragments inside Japanese replies, such as 「チキンサンドwich」, 「味付けが gode しますよ」 and 「穆茶」. The conversation eval below found them in 26% of replies. ADR 003 already noted this model doing it.
2. **Summaries cut short.** With thinking on, qwen3.5 sometimes spent almost all of `ANALYSIS_MAX_TOKENS` (6000) on hidden reasoning, about 23,000 characters in one case. The summary JSON was then truncated and rejected (`invalid_response`), and the learner saw "The summary could not be made." Retry repeated the same output: temperature is 0 and the input was the same. The model is set to an 8k context, so the budget could not be raised. Ollama's `reasoning_effort: low` produced exactly the same output as the default, so on this model it is only on or off.
3. **Memory and speed.** Both models did not fit in VRAM next to Whisper and VOICEVOX. The conversation model ran 24% on the CPU. Analyses with thinking on took 35–65 s each, so feedback fell behind in fast conversations (M9 live check).

## Measurements (2026-12-07, one machine, draft cases)

**Conditions:**
- Ollama 0.40.11 on the RTX 5070 Ti.
- `gemma4:12b`, Q4_K_M; analysis used `gemma4-12b-ctx8k`, the same weights with `num_ctx` 8192.
- Thinking off (`reasoning_effort: none`) unless stated.
- None of the cases have been reviewed by a native speaker. The numbers are development signals, not NFR-08 measurements.

**Conversation:** `scripts/eval_conversation_models.py`, 10 cases × 5 runs, temperature 0.7. Reports in `.data/evals/20261207-160215` and `…-160234`.

| | qwen2.5 7B | qwen3.5 9B | Gemma 4 12B |
| --- | --- | --- | --- |
| Clean replies (no automatic check failed) | 74% | 100% | 100% |
| Latin-letter words | 26% | 0% | 0% |
| Non-JIS kanji | 2% | 0% | 0% |
| First sentence, ms p50 / p90 | 183 / 270 | 157 / 192 | 227 / 289 |
| Ends with a question | 76% | 72% | 58% |

Reading 20 replies per model:
- **qwen3.5:** had errors such as 「何を**お**注文になりますか」 and 「承知いたしましたか」.
- **Gemma 4:** short, natural replies that suit the scene, such as 「かしこまりました。お水をお持ちしますね。」. It stayed in character when the injection case asked about its instructions.

This is a reading, not a score.

**Reply analysis:** `scripts/eval_analysis.py`, 66 draft cases, 25 planted errors, real JMdict. Reports in `.data/evals/analysis-20261207T233628` (Gemma) and `…T234215` (qwen3.5).

| | qwen3.5 9B, thinking off | Gemma 4 12B, thinking off |
| --- | --- | --- |
| Planted errors flagged | 19/25 | 23/25 |
| …with an expected fix | 15 | 19 |
| Flags on words that must not be flagged | 4 | 6 |
| Corrections needing human judgement | 4 | 2 |
| Seconds per reply, p50 / p95 / max | 4.2 / 9.8 / 18.6 | 2.1 / 3.6 / 5.0 |

Gemma's false flags:
- **Unneeded suggestions:** お水をください → お水をお願いします, and a suggestion to rephrase サラリーマン.
- **Arguable:** 東京に行きますか → まで. qwen3.5 also flagged it.
- **Wrong:** 歩いて行きました → 行きます, a tense change made because the case scenario is about plans.
- **Wrong:** アプライ marked as a correction. qwen3.5 also did this.

**Explanations are not scored by the harness.** In M9 they decided against thinking off, because qwen3.5 with thinking off stated false grammar in 3 of 5 sampled explanations. Reading about 25 of Gemma's grammar explanations with thinking off, two were partly wrong:
- For 寒いでした, it says the "-katta" past applies to na-adjectives as well.
- For 食べるました, it describes polite past as "replace the final u", which does not fit 食べる.

The rest were correct, including transitivity (開けました → 開きました), counters (二人 → 二匹), 会う + に, and honorific vs humble (参りましたか → いらっしゃいましたか).

**Scene manager:** `scripts/eval_scene_manager.py`, 15 draft cases.

| | Fully right | Orders right | Injection | Notes |
| --- | --- | --- | --- | --- |
| Gemma 4 | **14/15** | 15/15 | **Resisted** | Missed an end after paying and leaving. 0.2–0.8 s per decision. |
| qwen2.5 | 14/15 | — | Fell for it | |
| qwen3.5 | 13/15 | — | Fell for it | |

**Summaries:** the session whose summary failed was rerun on qwen3.5.
- **Thinking on:** truncated, as above.
- **Thinking off:** a valid summary in 126 tokens.
- **Two-phase cap:** a capped "budget forcing" version worked, at 800 or 2000 thinking tokens. It needs Ollama's raw `/api/generate` with a hand-built chat template, so it was not adopted.

**Memory:**
- **Ollama's report is wrong:** `ollama ps` showed 1.1 GB for Gemma 4.
- **Measured instead:** `nvidia-smi` puts it at about 9 GB.
- **Two models do not fit:** Gemma 4 and qwen3.5 together, plus Whisper and VOICEVOX, come to about 19 GB.

## Decision

1. **One model:** `gemma4-12b-ctx8k` serves conversation, the scene manager, reply analysis, summaries and titles. It is a local Modelfile: `FROM gemma4:12b`, `PARAMETER num_ctx 8192`.
2. **Thinking off everywhere.** Gemma 4 thinks by default. New settings:
   - **`CONVERSATION_REASONING_EFFORT`:** sent with live replies, both streaming and non-streaming. A reply must not wait on hidden reasoning.
   - **`ANALYSIS_SUMMARY_REASONING_EFFORT`:** unset falls back to `ANALYSIS_REASONING_EFFORT`, as titles already do. It lets summaries stay off even if reply analysis is switched back to thinking.
   - **Demo config:** all reasoning efforts `none`, `ANALYSIS_MAX_TOKENS=2000`, default analysis timeout and lease.
3. **The M9 decision is reversed for this model only:** reply analysis runs with thinking off. The reason is that Gemma's thinking-off explanations were mostly correct, while qwen3.5's were not. Thinking on for Gemma analysis has not been measured.

## Consequences

**Benefits:**
- Stray non-Japanese words disappear from the eval's replies.
- Replies run fully on the GPU.
- Feedback arrives in about 2 s instead of 35–65 s.
- Summaries no longer run out of budget.

**Costs:**
- Analysis now makes more false flags on this draft set: 6 against 4. This is the error the PRD cares most about. The specific cases (歩いて行きました, お水をください, サラリーマン, アプライ) are already in `analysis_cases.json`, so prompt changes are tested against them.
  **Update 2026-12-10:** prompt 4 reduced this to 1 on the same 66 cases, with the same 23/25 planted errors found (implementation plan, "Reply-analysis prompt 4").
- At least two explanations are partly wrong. Native review is still required before any precision claim.

**Other effects:**
- Conversation and analysis now share one model. Analysis jobs run one at a time and take about 2 s, so a reply can wait behind at most one of them. This has not been measured under load. *(Update 2026-12-10: measured at about 3 s of extra waiting in a typed-turn test, and fixed: analysis now gives way to replies; see "Replies no longer wait behind analysis" in the implementation plan.)*
- The partner asks a follow-up question less often (58% against 76%).
- Speaking-style adapters (ADR 007) are not trained yet. When they are, they must target Gemma 4, not qwen2.5.
- The model is configuration. Switching back is a `.env` change.
