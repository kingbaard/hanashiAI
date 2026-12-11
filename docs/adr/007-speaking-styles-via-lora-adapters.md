# ADR 007 — Speaking styles of the AI partner, served by LoRA adapters

**Status:** Accepted · **Date:** 2026-12-06 · **Amended by:** [ADR 020](020-business-style-from-the-prompt.md) (business needs no adapter), [ADR 021](021-close-friend-from-the-prompt.md) (nor does close friend) · **Amends:** PRD §4.1 (adds FR-006), TDD §4.1 (`sessions`), §6 (analysis context); API spec (`/speaking-styles`, `Session`, `SessionCreate`)

## Context

The learner wants to practise with a partner who speaks a particular way: Kansai dialect
(関西弁), business Japanese, or the way a close friend talks. A system prompt alone moves a 7B
model only a little toward a dialect, so each style is to be spoken by a LoRA adapter fine-tuned
for it. The PRD had no requirement covering this, and the analyzer would mark correct dialect
forms (あかん, ほんま, ～へん) as errors against standard Japanese.

## Decision

1. **A fixed style catalog** in `backend/app/domain/styles.py`: `standard`, `kansai`, `tsugaru` (added 2026-12-10),
   `business`, `close_friend`, each with titles, a description, the registers it can be spoken
   in, a one-line partner instruction and an analyzer note. IDs are stored on sessions and are
   never renamed. Product content, not configuration.
2. **Adapters are configuration.** `CONVERSATION_STYLE_MODELS` maps a style ID to the model name
   under which the conversation server serves its adapter (Ollama: a model built with `ADAPTER`
   in its Modelfile; vLLM: a `--lora-modules` name). The OpenAI-compatible adapter sends that
   name as `model`; `standard` uses `CONVERSATION_MODEL`. No adapter or model name is in the
   frontend.
3. **Unconfigured styles are listed but cannot be chosen.** `GET /api/v1/speaking-styles`
   returns every style with `available` and `unavailable_reason: adapter_not_configured`; the
   New session form shows them disabled with the reason. Creating a session with an unavailable
   style returns 422 `style_unavailable`. **There is no prompt-only fallback**: if an adapter is
   removed after a session was created, its replies fail with `configuration_error` rather than
   silently coming from the base model.
4. **Chosen at session start and fixed for the session**, like scenario and register. The
   register must be offered by both the scenario and the style (close friend is casual only, so
   it does not fit the polite-only restaurant scenario); the default register is the first one
   both offer.
5. **The analyzer is told.** Reply analysis and the session summary receive the style and its
   note: forms that fit the style are not errors and register is judged against the style's
   expectations. Real grammar errors are still reported. Prompt versions were bumped
   (`conversation-5`, reply analysis +1, `session-summary-prompt-2`).
6. **Provenance:** the assistant turn's `model_id` is the adapter model actually used, so the
   export shows which adapter spoke each reply.

## Consequences

- Migration `0010` adds `sessions.speaking_style` (default `standard` for existing sessions).
- No adapters exist yet. Training them (data, base model, evaluation) is separate work; until
  then every non-standard style shows as unavailable unless an operator configures one.
- Nothing measures how well an adapter speaks its style; that is an evaluation task for when
  adapters exist. The fake provider has canned per-style replies for tests only.
- The analyzer's acceptance of dialect depends on the analysis model following the note; it is
  only tested on prompt content and the fake analyzer.
