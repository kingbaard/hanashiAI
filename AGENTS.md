# Agent Instructions — hanashiAI

These instructions apply to coding agents modifying this repository. Read `docs/PRODUCT_REQUIREMENTS.md`, `docs/TECHNICAL_DESIGN.md`, `docs/IMPLEMENTATION_PLAN.md`, and `docs/API_SPECIFICATION.yaml` before architectural changes.

## Mission and priority

Build a **desktop-browser-first** Japanese AI conversation trainer with editable ASR transcripts, independently generated trustworthy language feedback, JMdict-backed vocabulary lookup, and four analysis tabs. **Ship P0 requirements first.** Never implement pitch-accent scoring, mora analysis, or phoneme pronunciation evaluation without an explicitly revised PRD.

Document precedence:

1. `docs/PRODUCT_REQUIREMENTS.md` — what users must be able to do; P0/P1/P2 priorities.
2. `docs/TECHNICAL_DESIGN.md` — adopted design decisions and invariants.
3. `docs/API_SPECIFICATION.yaml` — proposed public API contract.
4. `docs/IMPLEMENTATION_PLAN.md` — sequencing and milestone completion criteria.

If files conflict, **do not silently pick one**. Resolve with a narrow documented decision, update affected specifications, and mention it in your handoff. Favor the simplest solution that satisfies P0 and retains specified adapters.

## Architecture rules

- Frontend: Next.js + React + TypeScript; target desktop Chrome, Firefox and Edge at 1280×720+. No smartphone-first UI.
- Backend: FastAPI + Pydantic + PostgreSQL; Docker Compose and Caddy on CPU host. Do not add Kubernetes, microservices or a GPU to the Compose stack. (MVP demo: the conversation model may run on the developer's own GPU outside Compose, behind the OpenAI-compatible adapter; [ADR 003](docs/adr/003-local-conversation-llm-for-mvp-demo.md). The one exception is the opt-in grader stack in `grader/`, which runs the real models in Compose on an NVIDIA GPU ([ADR 042](docs/adr/042-grader-stack.md)); keep the main stack GPU-free.)
- Keep `ConversationModel`, `AnalysisModel`, `SceneManager` ([ADR 009](docs/adr/009-scene-manager.md)), `SpeechRecognizer`, `SpeechSynthesizer`, `DictionaryProvider`, and `AudioStore` behind tested interfaces. Provider and model IDs are configuration, not frontend constants.
- Conversation response path (ASR → **fast** conversation model → TTS; each hosted or local per ADR 003/004) **must never wait** for grammar or loanword analysis. Analysis is asynchronous via durable jobs with revision checks.
- Keep immutable original audio, original ASR transcript, each confirmed/edited transcript revision, AI replies and analysis versions distinct.
- Store structured and schema-validated AI feedback with exact Unicode code-point spans. Never show stale feedback for a newly edited transcript.
- JMdict/Jamdict data is the dictionary source; SudachiPy provides morphological/token information. Don't fabricate dictionary senses or treat dictionary absence as proof of incorrect Japanese.
- **No authentication in the MVP demo** ([ADR 002](docs/adr/002-defer-authentication-for-mvp-demo.md)): a single seeded demo user is returned by `get_current_user()`. Do not add login, OIDC or session cookies unless a new ADR re-enables them. Keep data owner-scoped (`owner_user_id`) and pass the owner explicitly to repositories. Mutating `/api/v1` requests must pass the `Origin` check. No long-lived model provider keys in browser code.

## Mandatory Japanese analyzer behavior

For every learner reply, check grammar, naturalness, register, and **English-derived/English-looking lexical usage**. Distinguish established Japanese loanwords (外来語), 和製英語, code-switching and possible false friends. Determine whether the specific expression fits its *intended meaning, collocation, social register and scenario*. Accept normal Japanese words such as アプリ and コンビニ. Do not call マンションに住んでいます wrong by assuming the English meaning of “mansion.” エビデンス vs 証拠 can be a context/register distinction, not automatically a grammatical error. Cite a real dictionary entry/sense only when actually retrieved. Withhold unjustified criticism; uncertainty and valid alternatives are not learner mistakes.

Never output an arbitrary LLM self-reported percentage as statistically calibrated correction confidence. Do not claim to assess audio pronunciation from a transcript.

## Development workflow

1. Implement **one** milestone from `docs/IMPLEMENTATION_PLAN.md` at a time; identify relevant PRD IDs.
2. Favor vertical, end-to-end slices over massive speculative scaffolding.
3. Add or revise Alembic migrations, Pydantic models, OpenAPI contract, frontend client types and tests together.
4. Use deterministic mock providers in CI. External paid API calls and recording uploads are opt-in and must be cost-bounded.
5. Use typed provider errors, bounded retries, job idempotency, and safe timeouts. Never retry in a way that duplicates a learner turn or AI reply.
6. Scope **every** lookup and mutation by owner (the demo user for now). Sanitize/escape displayed user and LLM text; never trust transcripts as system instructions.
7. Run available lint, format, type checks and relevant tests before claiming completion; report what was actually run. Never claim tests passed if they were not executed.
8. Update documentation and ADRs when changing major choices, state transitions, data contracts, or privacy behavior.

## Testing minimums

- `Origin` check rejection for new mutating endpoints. (Cross-user denial and CSRF tests are deferred with authentication; ADR 002.)
- Revision change while old analysis is running; stale run must not become current.
- Idempotent upload retries and durable worker restart/lease recovery.
- Japanese word lookup, alternate senses and Unicode-safe furigana offsets.
- Analyzer cases: valid alternatives, genuine grammar errors, contextual loanwords and uncertain expressions.
- Desktop browser keyboard controls, accessible mic states and 1280×720 layout.
- Failure injection: analyzer unavailable while conversation still succeeds.

## Required completion report

State: milestone and PRD IDs; changes; files touched; migrations; commands/tests actually run with results; unverified assumptions; known issues; next milestone. Explicitly label placeholders, mocks, and nonfunctional integrations. **No invented metrics, vendor results or compliance claims.**
