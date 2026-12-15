# Reflection notes (facts and evidence only; the prose is yours)

## 1. Compared with PA2's data contracts

- **What carried over and held.**
  - Every agent boundary is a Pydantic model: `ConversationContext`, `SceneManagerInput`,
    `ReplyAnalysisInput`, `ReplyAnalysisOutput` and `ToolCall`.
  - The analyzer's output is JSON-schema-constrained at the server and re-validated (`validate_spans`).
  - Scene tool arguments are validated against enums built from the current scene, such as menu ids.
- **What contracts did not catch.**
  - *Injection 2:* the citation `jmdict:1130040` sense 1 was schema-valid and referentially valid
    (it had been retrieved), but semantically false. A contract checks shape and references, not
    meaning.
  - *Injection 3:* memory lines were valid strings, but stale or a question.
- **New controls that contracts don't express.**
  - Revision checks against races in time (E11, stale analyses).
  - The circuit breaker: behaviour over time across calls.
  - Relationship and age rules at read time.

## 2. The most fragile component

Candidates, with evidence:
- **The shared llama-server :8095.** Every LLM role depends on it. In injection 1 only analysis was
  cut. Had the shared server failed, the breaker would open for all roles together: one failure
  domain. It holds VRAM for 12B plus adapters, with no second instance.
- **The analyzer's grounding.** The model ignored retrieved senses that contradicted its prior (6
  of 6 runs), so the dictionary does not control verdicts for common words. The verifier passes
  citations that contradict the explanation.
- **Memory recall threshold.** The margin of 0.055 was tuned on 24 draft queries. On holdout it
  abstained on 2–3 of 4 unanswerable queries; questions near a stored topic recall that topic.

## 3. The model-replacement test (what breaks if you swap the model)

- **Partner, scene manager and analyzer** are configuration (`*_MODEL`, `*_BASE_URL`),
  OpenAI-compatible, so the code survives a swap.
- **What would not survive:**
  - LoRA adapters (speaking styles, level, dialects) are trained for Gemma 4 12B. A new base model
    needs retraining, or those styles turn off (adapter check → CONFIGURATION_ERROR).
  - Prompt versions were tuned on Gemma. For example, "act-prompt-5", and the `/do` fairness check
    re-asks once.
  - The analyzer's behaviour on the holdout set is untuned for a new model: re-run before trusting.
- **Embedding model:** a different model changes the score distribution, so `MEMORY_MIN_MARGIN`
  must be re-tuned with `scripts/eval_memory.py`. Old vectors of another size are skipped, but a
  same-size model would be silently mixed (FMA row 7 area, an open gap). The fix would be storing
  the model id per item.
- **What protects the system regardless of model:** the server computes the bill and draws chance;
  `apply_calls` validates; the verifier checks quotes and spans; summary counts come from verified
  findings.

## 4. What you would build differently

- **Defer from the first transport failure.** Injection 1 lost one analysis permanently before the
  breaker opened. (Done after the injection: connection failures now defer analysis-lane jobs for up
  to an hour, and a failed reply's feedback has a "Try again" button.)
- **Store `embedding_model` on each memory item.**
- **Verify citations by content,** not only by id (E12).
- **A learner-facing memory view with delete.**
- **Contradiction handling at write time,** instead of "the later one is true" in the prompt.
- **A separate small model server for analysis**, to split the single GPU failure domain if VRAM
  allows.
- **A confidence signal from the partner** ("I'm not sure what we agreed"). In the memory-off A/B
  it confidently answered wrong (1 of 5).
- **MCP was not used.** Every tool is in-process and server-validated. Exposing the dictionary as an
  MCP server would be the natural place if other clients needed it.
