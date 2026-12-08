# ADR 003 — Local conversation LLM for the MVP demo (OpenAI-compatible adapter)

**Status:** Accepted (M2); model choice superseded by [ADR 010](010-gemma4-single-local-model.md) (the adapter and the rest stand) · **Date:** 2026-12-02 · **Amends:** PRD v0.4 §1.2/§8 ("hosted" conversation model,
"no local general LLM"), TDD §1 (LLMs, deployment "no managed GPU"), AGENTS.md ("fast hosted conversation model",
"Do not add … a dedicated GPU")

## Context

The documents specify a *hosted* fast conversation model and exclude locally hosted general-purpose
LLMs and GPUs. For the MVP demo the author has a local NVIDIA GPU (RTX 5070 Ti, 16 GB) running
Ollama, and prefers to avoid paid API calls for now.

## Decision

1. The conversation role may be served by a **local** model for the MVP demo. The default
   configuration targets Ollama's OpenAI-compatible endpoint with `qwen2.5:7b-instruct`, the
   model already installed.
2. The adapter is a **generic OpenAI-compatible Chat Completions client**
   (`CONVERSATION_PROVIDER=openai_compatible`), written with `httpx` and no vendor SDK. Pointing
   `CONVERSATION_BASE_URL` at another server (llama.cpp `llama-server`, vLLM, LM Studio) or a hosted
   OpenAI-compatible API, and setting `CONVERSATION_API_KEY`, needs no code change.
3. The model runs on the **host**, not in Compose. Containers reach it through
   `host.docker.internal` (mapped to the host gateway). No GPU, CUDA image or model weights are added
   to the Compose stack or images, and the CPU-host deployment shape is unchanged.
4. Nothing else changes. Only the conversation role is local. The analysis role stays behind
   `AnalysisModel` (fake until M6; a local or hosted analysis model needs its own decision). ASR/TTS
   remain hosted adapters (M3). The conversation and analysis roles stay independently configurable,
   and the voice path still never waits for analysis.

## Consequences

- No per-token cost for the conversation role (`cost_estimate_usd` stays null for it). Latency
  depends on the local GPU and model and is **unmeasured**: the PRD latency targets remain
  hypotheses.
- Small local models produce weaker Japanese. In a manual probe on 2026-12-02,
  `qwen2.5:7b-instruct` appended a stray non-Japanese token (`pływ`) to an otherwise correct
  reply. In the M2 smoke test it produced stray Latin fragments (`menus`, `eslaurant`) in otherwise
  correct, in-role replies, and one ungrammatical phrase (`お待ちおりません`); in the M3 browser test
  a reply contained `icap_reasonic`. Output is shown as generated, not silently filtered. Model choice is configuration; a larger
  model (one that fits in 16 GB) or a hosted model may be needed for a convincing demo.
- The demo requires the host's LLM server to be running. If it is unreachable, turns fail with a
  typed `unavailable` error after bounded retries, and the UI shows a retryable failure.
- `APP_ENV=production` no longer requires an API key for an `openai_compatible` conversation
  provider, since local servers are usually keyless. Other roles still require keys.

## Reverting

Set `CONVERSATION_BASE_URL` and `CONVERSATION_API_KEY` to a hosted OpenAI-compatible endpoint, or add a
vendor adapter behind `ConversationModel`, then record the provider benchmark (TDD §13 item 2).
