# hanashiAI

hanashiAI is a **desktop-browser-first** Japanese conversation practice application. Spoken turns use a hosted Japanese ASR → fast conversation LLM → hosted TTS pipeline. Reply and conversation analysis use a separate, stronger hosted LLM asynchronously. Learners can correct ASR transcriptions and inspect version-matched feedback, including whether English-derived expressions actually fit conversational Japanese. Vocabulary lookups use a local, licensed JMdict dictionary adapter.

## Status: milestones M0–M5, M7 and M8 implemented; M6 pipeline done (quality gate open); M3.5 (live conversation) in progress

What exists:
- **M0:** Compose stack (Caddy, Next.js, FastAPI, worker, PostgreSQL), validated settings, Alembic migrations, health endpoints, provider interfaces with **deterministic fake (mock) adapters only**, OpenAPI contract-drift test, browser-bundle secret scan, CI.
- **M3.5 slice 1:** hands-free conversation: press "Start conversation" once, then just talk. Browser voice-activity detection (Silero VAD, served by this app) sends each turn when you pause (0.8 / 1.2 / 2 s); the mic is released while the AI answers and speaks; mute / Stop / Esc; push-to-talk and typing remain ([ADR 005](docs/adr/005-prioritize-live-conversation.md)).
- **M3.5 slice 2:** streamed replies: the reply is written, spoken and played sentence by sentence (LLM stream → sentence split → VOICEVOX per sentence → Server-Sent Events → Web Audio), so the AI starts talking before it has finished thinking; workers wake on `NOTIFY` instead of polling. 
- **M3.5 slice 3:** barge-in: just start talking while the AI speaks and it stops; your words become the next turn, and only the part of the reply you heard counts as said. The transcript marks the unheard rest. Switch it off with "Let me interrupt the AI by speaking"; headphones are recommended, because echo from speakers has not been tested yet. Next: slice 4 (conversational polish).
- **M3:** voice turns in the browser: record (MediaRecorder, mic choice, Esc to cancel) → private upload (decoded and validated) → local Whisper ASR (kotoba-whisper-v2.0) → LLM → VOICEVOX speech → replay of both recordings; per-stage safe retries; stage timings in telemetry ([ADR 004](docs/adr/004-local-asr-tts-for-mvp-demo.md)).
- **M2:** typed conversation turns (text mode until voice in M3) → durable job queue with separate voice/analysis lanes → conversation model via an OpenAI-compatible adapter (local Ollama by default, ADR 003) → persisted, ordered replies; idempotent retries; usage telemetry. The analysis lane runs the **fake** analyzer and does not store results yet (M4/M6).
- **M1:** demo user and profile preferences (skill level, explanation language, furigana), scenario catalog (PRD §2.1), create/list/open sessions, pause/resume/end lifecycle, `Origin` check on all mutations.

No authentication by design: the MVP demo runs as a single built-in demo user and is meant for localhost or a private network ([ADR 002](docs/adr/002-defer-authentication-for-mvp-demo.md)).

- **M7:** the session page is a two-column workspace: the conversation on the left, an analysis panel on the right with a reply selector and four tabs: Conversation Analysis (verified counts by category, up to three practice areas, each linked to its reply), Reply Analysis (recording, editable transcript with furigana, numbered feedback markers linked to the findings), Vocabulary and Grammar (whole session or one reply; every entry links to where it was used). Grammar patterns are found by fixed tokenizer rules, not a model.
- **M8:** ending a session queues a written conversation summary (recap, topics, strengths citing replies) in the background; it is shown only while it matches the replies and their analyses as they are now, and is rebuilt after a correction. Counts and practice areas come from verified findings, not from the model. Sessions can be reopened from the list, exported as JSON (every transcript version, AI replies and every analysis with its model and dictionary provenance; no audio) and deleted (see [Data deletion and backups](#data-deletion-and-backups)).

- **Speaking styles (ADR 007):** the New session form offers standard Japanese, Kansai-ben, business and close friend. Each non-standard style is spoken by a LoRA adapter named in `CONVERSATION_STYLE_MODELS`; styles without one are shown disabled. The analyzer is told the style, so dialect forms that fit it are not errors. No adapters have been trained yet.
- **Session titles:** after two exchanges, and again when the session ends, the analysis model names the conversation (e.g. "Ordering ramen and gyoza"); the list and the session header show it, with the scenario kept beside it.
- **Answering your partner (ADR 008):** each reply is also checked for whether it answers the question the AI partner just asked. An ignored question is shown as a correction, quoting the question, with a reply that answers it; the summary says where questions went unanswered.
- **Scene manager (ADR 009):** a restaurant session has a shop, a menu with prices, the order and the bill, shown in a scene card and given to the partner as facts. After each reply a separate model call (only tool calls, off the reply path) records orders and the stage; the server checks every call and computes the bill. When the conversation has finished, the partner offers to end the session. Ending is never automatic.
- **Objectives (ADR 011):** "Give me objectives" on the New session form has HanashiAI write a few goals for the conversation (e.g. "Order the 味噌ラーメン.") and tick them off as you reach them; the summary shows which you reached. Your partner is not told them. If they cannot be written, standard objectives are used.
- **A partner who is a person (ADR 012):** every session's partner has a name, a life, opinions, a mood and an aim of their own (a waiter with a favourite dish, a colleague worried about a deadline), picked per session. The partner reacts and talks about itself, and asks questions less often.
- **Things happen (ADR 014):** now and then a line such as 「外で雨が降り始めます。」 appears in the conversation, and the partner knows about it. Your own actions are never narrated.
- **Interface (ADR 015):** Home, Practice, History, Dictionary and Settings. A session puts your partner, the transcript and the microphone first; **Feedback** opens the analysis beside them, and an ended session opens as a review. Light and dark themes (Settings).
- **One local model (ADR 010):** Gemma 4 12B (`gemma4-12b-ctx8k`, `make local-model`) serves conversation, the scene manager, analysis, summaries and titles, with thinking off. It replaced qwen2.5 7B, whose replies had stray English or Chinese words, and qwen3.5 9B, whose hidden reasoning could cut summaries short.

What does **not** exist yet: a *validated* analysis model. Local analyzers (`qwen3.5:9b`, then Gemma 4 12B) have been run on draft (not native-reviewed) cases, with results recorded in the implementation plan (M9) and ADR 010; no precision figure exists until native review. Apart from the dated, single-machine measurements in ADR 004 and ADR 010, latency, cost and correction-quality figures in the docs are targets, not measurements.

## Quick start

```sh
cp .env.example .env
make dev-up            # docker compose -f compose.yaml -f compose.dev.yaml up --build ...
open http://localhost:8080
```

Checks (what CI runs): `make check` — or individually `make backend-check` / `make frontend-check`. Backend tests start an embedded PostgreSQL automatically when `TEST_DATABASE_URL` is unset. See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for services, production TLS/secret requirements and health checks.

## PA3 (agentic prototype): how to run and grade it

The report, failure-mode table, eval suite and injection write-ups are in
[`docs/pa3/`](docs/pa3/). The PDF is `docs/pa3/report.pdf`.

**1. The full system with its real models: one command.** This is the configuration the report
describes. Gemma 4 12B with its LoRA adapters runs the partner, scene manager, analyzer and
summariser; multilingual-e5-small runs memory; JMdict serves retrieval. Everything runs in Docker
([ADR 042](docs/adr/042-grader-stack.md)).

Needs:
- Docker with Compose v2;
- an NVIDIA GPU with about 12 GB of memory (16 GB with speech);
- the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html);
- about 20 GB of disk.

```sh
grader/run.sh            # type your replies
grader/run.sh --speech   # or: speak, with Whisper and VOICEVOX voices
```

Then open http://localhost:8080. The script checks the machine first. The first start downloads
about 9 GB (models checked by SHA-256) and takes 10–30 minutes; follow it with
`grader/run.sh --logs`. Later starts take about a minute. Stop with `grader/run.sh --down`, or
`grader/run.sh --down --wipe` to also delete its data and downloads. Use `GRADER_PORT=8081
grader/run.sh` if port 8080 is taken.

**2. Eval suite: no GPU, no model server, about 30 s.** Needs Python with
[uv](https://docs.astral.sh/uv/). PostgreSQL is started automatically.

```sh
cd backend && uv sync && uv run pytest tests/test_pa3_eval_suite.py -v
```

Expected: 17 passed (16 cases and a check of the suite's shape). E12 was a known gap in PA3; the
citation check of [ADR 050](docs/adr/050-citation-check.md) closed it.

**3. Without a GPU: mock models.** Every agent, the job queue, the breakers and memory run, but
with deterministic fake models, so the replies are canned:

```sh
cp .env.example .env
cat >> .env <<'EOF'
CONVERSATION_PROVIDER=fake
ASR_PROVIDER=fake
TTS_PROVIDER=fake
EMBEDDING_PROVIDER=fake
EOF
make dev-up      # then open http://localhost:8080
```

The live injection runs are reproduced by `docs/pa3/injections/poisoned_dictionary.py` and by the
steps in the report, section 3.

## Read in this order

1. [`AGENTS.md`](AGENTS.md) — development constraints and coding-agent instructions.
2. [`docs/PRODUCT_REQUIREMENTS.md`](docs/PRODUCT_REQUIREMENTS.md) — PRD v0.4.
3. [`docs/TECHNICAL_DESIGN.md`](docs/TECHNICAL_DESIGN.md) — components, tables, concurrency/invalidation rules, security, deployment.
4. [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md) — milestone-by-milestone work with exit tests.
5. [`docs/API_SPECIFICATION.yaml`](docs/API_SPECIFICATION.yaml) — OpenAPI 3.1 contract, grown per milestone ([ADR 001](docs/adr/001-docs-layout-and-incremental-api-spec.md)).
6. [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) — local and production operation.

## Layout

```text
backend/    FastAPI app (app/), worker (app/worker.py), providers (app/providers/), Alembic, tests
frontend/   Next.js + TypeScript (src/app/), generated API types (src/lib/api/), tests, bundle scan
docs/       PRD, technical design, plan, API spec, deployment, ADRs
compose.yaml, compose.dev.yaml, Caddyfile, .env.example, Makefile, .github/workflows/ci.yml
```

## Established choices

| Concern | Choice |
|---|---|
| Primary UI | Desktop web: Next.js, React, TypeScript |
| Backend | FastAPI, Pydantic, PostgreSQL |
| Runtime | Docker Compose + Caddy + CPU VPS |
| Voice interaction | Browser recording, ASR, fast conversation LLM and Japanese TTS. MVP demo: all local (Ollama, faster-whisper, VOICEVOX; [ADR 003](docs/adr/003-local-conversation-llm-for-mvp-demo.md), [ADR 004](docs/adr/004-local-asr-tts-for-mvp-demo.md)) |
| Analysis | Separate hosted stronger LLM; durable asynchronous jobs and transcript revision checks |
| Dictionary | JMdict English in a local SQLite built by our importer (ADR 006), with SudachiPy tokenization |
| Out of scope for MVP | Pronunciation/mora/pitch scoring, smartphone-native UI, WebRTC; a GPU inside the deployed stack |

## Data deletion and backups

Deleting a session (FR-100) hides it from every endpoint immediately. A `purge_session` job then deletes its turns, transcript revisions, analyses, summaries and telemetry, and every audio file (recordings, whole replies and streamed reply sentences), retrying with backoff if storage fails; the session row is removed last. A purge that keeps failing leaves the session hidden in state `deleting` with the audio keys still to remove in `sessions.purge_audio_keys`; to see these: `SELECT id, deletion_requested_at, purge_audio_keys FROM sessions WHERE status = 'deleting'`, and to retry: set the `purge_session:<id>` job back to `queued`. The demo stack makes **no backups**; if you add database or volume backups, deleted sessions remain in them until those backups expire, so publish that retention period. Exports are files you download; they are not tracked or deleted by the app.

## Important product caveats

- Corrections are hypotheses until validated; accepted alternatives should not be marked wrong.
- Loanwords are not inherently errors: analyzer must evaluate meaning and usage in context.
- Dictionary entry IDs and license provenance are source-backed; generated usage judgments are distinguishable.
- A correction to the ASR transcript is **not** a correction to the learner's Japanese.
- The PRD's latency and correction-precision thresholds are release **targets**, not attained benchmarks.
