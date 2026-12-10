# ADR 013: Serve Gemma 4 from llama-server, with a beginner adapter switched on per request

**Status:** Accepted and implemented; a spoken browser session is still to be checked · **Date:** 2026-12-10 · **Amends:** [ADR 003](003-local-conversation-llm-for-mvp-demo.md) (default server), [ADR 007](007-speaking-styles-via-lora-adapters.md) decisions 2 and 6 (how adapters are served and recorded), [ADR 010](010-gemma4-single-local-model.md) (server for the single model)

## Context

**There is now an adapter worth serving.** `level-beginner-v3` is a LoRA adapter that makes the partner's Japanese easier for beginners without flattening its personality. The one-line level instruction in the prompt had almost no measurable effect.

| | No adapter | v3 |
| --- | --- | --- |
| Blind preference, 45 beginner items (4 ties) | 10 | **31** |
| Beginner replies with a word outside the N5–N4 lists | 42–44% | 35–36% |

**The app cannot use it.** ADR 007 assumed that the model server exposes each adapter under its own model name. The installed Ollama (0.40.11) no longer supports LoRA adapters.

**All LLM roles share one model** (ADR 010), and the GPU cannot hold a second copy. So the adapter must apply to the partner's replies only, and not to grammar feedback, the scene manager, objectives, summaries or titles.

## Measurements (2026-12-10)

RTX 5070 Ti (16 GB), with the Whisper server also loaded; llama.cpp `aa16847`; one request slot; 16 requests per figure. Both servers used Ollama's own `gemma4:12b` weights. The llama-server rows have v3 loaded, on for replies and off for analysis.

| | Analysis | First sentence, replies only | First sentence, sent 0.3 s into an analysis | GPU in use, total |
| --- | --- | --- | --- | --- |
| Ollama (today) | 2.2 s | 364 ms | 2.8 s | 12.9 GB |
| llama-server | 4.5 s | 379 ms | 4.6 s | 11.8 GB |
| llama-server, two slots | 4.5 s | 369 ms | 4.6 s | 12.6 GB |
| **llama-server + draft model** | **2.2 s** | **355 ms** | **2.3 s** | 12.5 GB |

Times are medians.

- **The draft model is required.** Ollama ships a 465 MB draft model with `gemma4:12b` and uses it to predict several tokens at a time. Without it, analysis takes twice as long.
- **A request that omits `lora` gets every loaded adapter at full strength.** This held in 8 of 8 comparisons, even with `--lora-init-without-apply`. The llama.cpp README says omitted adapters default to 0, so its documentation cannot be relied on here.
- **A second slot does not help.** Requests with different adapter settings are not batched together.

## Decision

1. **llama-server replaces Ollama as the local server for every LLM role.** It runs on the host, outside Compose (ADR 003), from a pinned llama.cpp commit. Required settings:
   - Ollama's `gemma4:12b` weights and its draft model. Our own plain 4-bit conversion scored worse.
   - Ollama's sampling defaults: `--top-k 64 --top-p 0.95 --min-p 0 --repeat-penalty 1.1 --repeat-last-n 64`.
   - One slot and an 8192-token context.
2. **Every request to this server states the strength of every loaded adapter**, from every role. A role that uses no adapter sends 0 for each. This is built in one shared place (`app/providers/chat_client.py`), which is the only way the roles can call the server. As a second guard, the start script sets the server's own default to 0.
3. **The level chooses the adapter.** A session with skill level `beginner` and speaking style `standard` uses v3 at strength 1. Every other session uses no adapter. The level is the one stored on the session when it starts.
4. **Adapters are configured by name, never by number.** The server numbers adapters by load order, so the app looks the number up from the server's own list (`GET /lora-adapters`) before every request. That takes 3 ms when idle and about 16 ms when busy. It is not cached, because the server accepts an unknown number without an error. Settings:
   - `LLAMA_SERVER_BASE_URL`: roles that use this URL send adapter settings. Other servers and hosted APIs never receive them.
   - `CONVERSATION_LEVEL_ADAPTERS={"beginner": "level-beginner-v3"}`.
5. **Missing adapters:**
   - **None configured for the level:** use the base model. The prompt still carries the level instruction, so this is a normal setup, unlike a missing speaking style (ADR 007).
   - **Configured but not loaded by the server:** fail with `configuration_error`. Silently serving different Japanese would be hard to notice.
6. **Provenance:** the assistant turn's `model_id` records the model and adapter, for example `gemma4-12b+level-beginner-v3`. The server does not report the adapter, so the app adds it. No migration is needed.
7. **Speaking styles (ADR 007) use the same mechanism** once adapters exist: a style maps to an adapter name. The catalog, the API and the rule that a style has no fallback do not change. A style replaces the level adapter unless `CONVERSATION_BLEND_ADAPTERS=true`, which keeps both on at full strength (added 2026-12-10). It was tested first: the dialect survives, but the Japanese is not measurably easier, so it is off by default and **on in the demo because the project owner wants to show it**, not for quality. `model_id` then names both adapters.
8. **The person adapter (`partner-dpo-r3`) is not served.** It tied in both blind ratings: 32 to 30 against no adapter, and 22 to 20 when added to v3.

## Alternatives considered

- **Stay on Ollama without adapters:** simplest, but gives up the only change to beginner replies that clearly won a blind rating.
- **Merge v3 into the weights and keep Ollama:** the merged model would also serve analysis and other levels, or need a second copy of about 9 GB, which does not fit.
- **Load llama-server only for conversation, next to Ollama:** two copies of the model; does not fit.
- **vLLM:** supports adapters by name, but was not tried. It would need a different weight format and new memory and quality tests.

## Consequences

**Benefits:**
- Beginners get the adapter; other sessions and roles keep today's model.
- Another adapter adds about 130 MB of weights and a setting, not another model.

**Costs and risks:**
- **A role that forgets to send adapter settings changes behaviour silently.** Tests must cover every role's request, including streaming and repair requests.
- We maintain the server's build, flags and startup ourselves. The start command is `make llama-server`; a llama.cpp upgrade needs the checks below.
- The adapter only fits this base model. Changing model means retraining it.
- With v3, 2 of 50 conversation-eval replies contained English words, and one refusal mentioned a "system prompt".

**Limits of the evidence:**
- The blind rating is one person's, and that person also guided the training data.
- The word-list gain is small, and each figure comes from one run of 80 replies.
- Analysis was slightly weaker on llama-server than on Ollama for the new prompt (15/16 against 16/16 errors found on the tuning set, 15/16 against 14/16 on the holdout, with 3 against 2 of 37 correct sentences flagged). Runs vary by about this much.

**Solved separately (2026-12-10):** a reply used to wait behind a running analysis on either server, because both share one model. Analysis and other background jobs now give way to replies (`app/jobs/hold.py`). Results on llama-server are below.

## Checks on the final setup (2026-12-10)

Run through the app's own client on `tools/llama-server/serve.sh`. One run each unless noted.

| Check | llama-server | Ollama, for reference |
| --- | --- | --- |
| Conversation eval, v3 for beginners: clean replies | 97% of 30 | – |
| Conversation eval: first sentence, median | 346 ms | – |
| Scene manager: cases fully right (2 runs) | 22/24 both times | 22/24 (ADR 011), same two misses |
| Analysis, original 66: errors found / cases wrongly flagged | 22/25 / 1 | 23/25 / 1 |
| Analysis, dev2: errors found / cases wrongly flagged | 15/16 / 1 | 16/16 / 1 |
| Analysis, holdout: errors found / cases wrongly flagged | 16/16 / 2 | 14/16 / 2 |

**Whole sessions** through the real API and worker (typed turns, fake speech, 6 turns, 6 s between turns): free conversation as a beginner and as an advanced learner, and a restaurant as a beginner.
- Beginner replies were recorded as `gemma4-12b+level-beginner-v3`, advanced ones as `gemma4-12b`.
- Objectives, titles, analyses and summaries all completed.
- The first sentence took about 0.4 to 0.9 s after the first turn, which took up to 1.3 s. Feedback took a median of 4 to 5 s.

**Found on the way:** an analysis that cited an impossible dictionary sense was redone from scratch, which doubled its time. Such citations are now dropped and the answer is kept.

**Cancelling a request** to make way for a reply frees the model within about 1 s, against 0.06 s on Ollama. It only matters when the learner answers while an analysis is running.

**Still to check:** a spoken session in the browser as a beginner and at another level.

## Reverting

Point the `*_BASE_URL` and `*_MODEL` settings back at Ollama and clear `LLAMA_SERVER_BASE_URL` and `CONVERSATION_LEVEL_ADAPTERS`. Stored sessions are unaffected.
