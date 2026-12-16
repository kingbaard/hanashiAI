# hanashiAI — Agent Implementation Plan

**Version:** 0.1 | **Date:** 2026-11-23  
**Amended by:** [ADR 002](adr/002-defer-authentication-for-mvp-demo.md): no authentication in the MVP demo (single demo user).  
**Source of truth:** `PRODUCT_REQUIREMENTS.md` v0.4. **Design baseline:** `TECHNICAL_DESIGN.md`. **API contract:** `API_SPECIFICATION.yaml`.

This plan is structured so a coding agent can complete, validate, and commit **one milestone at a time**, without trying to implement the entire application in one run. Implement P0 before P1. An incomplete milestone must not be reported as complete.

## Working agreement for each milestone

1. Read `AGENTS.md`, the relevant PRD requirement IDs and the matching TDD sections.
2. State the smallest vertical slice and tests that demonstrate success; identify assumptions requiring decisions.
3. Implement migrations, backend, client and tests together where the slice requires them. Use fake providers in CI; paid network API tests are opt-in.
4. Run formatter, static checks, unit/integration tests and relevant E2E scenarios. If a command cannot run, record why; never fabricate a passing result.
5. Update API specification and design docs if a deliberate contract/architecture change was made; make an ADR for consequential changes.
6. Report files changed, tests actually run, risks/known failures, and the single most useful next step. Preserve work in meaningful git commits.

## Definition of done (applies to every milestone)

- Implementation meets listed exit tests; error paths are tested, not just the happy path.
- Type checking and linting pass for modified code; migrations apply from a clean database.
- No credentials in git/browser bundle/log output. (Cross-user access tests return with authentication; ADR 002.)
- Data contracts match FastAPI-generated OpenAPI and `API_SPECIFICATION.yaml`.
- Japanese text, Unicode code-point spans, and accessibility are tested where relevant.
- No unrequested P1/P2 features have been added as prerequisites.

## Dependency and priority map

```text
M0 Repo/bootstrap
  └─ M1 Demo user + sessions + persistence
      ├─ M2 Text conversation vertical slice
      │   └─ M3 Voice + ASR/TTS
      ├─ M4 Transcript revisions + job correctness
      │   └─ M6 Reply analyzer + confidence/loanwords
      └─ M5 Dictionary + tokenization
          └─ M6 Reply analyzer + confidence/loanwords
M3 + M4 + M6 ── M7 Desktop four-tab experience
M6 + M7 ────── M8 Session aggregate + history/export/delete
M0–M8 ──────── M9 Release hardening + live provider comparison
P1 after release: disputes, saved vocabulary, streaming, targeted practice.
```

The sequence below is optimized for testability, not strict prerequisites: M4 can begin before M3 is finished if needed.

---

## M0 — Repository, local deployment, and contract scaffolding

**PRD trace:** FR-110, FR-111, FR-115; §8.1–8.4; NFR-10.  
**Deliver:** monorepo structure, `compose.yaml`, backend and frontend minimal apps, `.env.example`, Pydantic settings, Postgres, Alembic, Caddy local setup, test harness, formatting/typing scripts, and basic provider protocols.

**Tasks**
- Create `frontend/` Next.js TypeScript app, `backend/` FastAPI app and worker entrypoint.
- Define Docker health checks and persistent Postgres, dictionary and audio mounts; do not expose Postgres to internet.
- Provide a local-development Compose profile and documented production TLS/secret requirements.
- Generate OpenAPI at runtime and add a contract-drift test against checked-in spec.
- Implement fake ASR, conversation, analysis, TTS and dictionary adapters from deterministic fixtures.
- Pin dependencies and add CI commands for Python and TypeScript formatting, linting and test execution.

**Exit tests**
- Fresh checkout can start all containers with documented commands using mock providers; backend `/health/live` and `/health/ready` and frontend load.
- `alembic upgrade head` works on an empty Postgres volume.
- No vendor SDK or provider key exists in the browser bundle; mock provider tests pass.

**Not yet:** implementing any real Japanese analysis, user profile, or recording.

## M1 — Demo user, profile, sessions

**Status:** implemented 2026-12-02 (see README for verification scope).

**PRD trace:** FR-002–004 (FR-001 deferred by ADR 002).  
**Deliver:** seeded single demo user; profile preferences; create/list/detail/pause/resume/end sessions; `Origin` check on mutations; owner-scoped repositories and base user/profile/session/turn migration.

**Tasks**
- Migration creating `users` (nullable `oidc_issuer`/`oidc_subject`, `is_demo`), `profiles`, `sessions`, `turns`; seed exactly one demo user + profile.
- One `get_current_user()` dependency returning the demo user. Every repository method still takes the owner explicitly (keeps the future auth change local).
- Reject mutating `/api/v1` requests whose `Origin` is not in `ALLOWED_ORIGINS` (403).
- Add session state machine `active` → `paused` → `ended` (and deletion state), scenario/register validation and chronological turn numbers.
- Implement `GET /api/v1/me`, `PATCH /api/v1/me/preferences`, `GET /api/v1/sessions`, `POST /api/v1/sessions`, `GET /api/v1/sessions/{id}`, and session lifecycle actions; add them to `API_SPECIFICATION.yaml` and regenerate frontend types.
- Frontend: scenario/register/level selection, session list, start/pause/resume/end.

**Exit tests**
- Open app, select register/scenario, start/pause/resume/end session; preferences persist after reload.
- Invalid state transitions (e.g. resuming an ended session) are rejected; unknown session IDs return 404.
- A mutating request with a foreign `Origin` is rejected.

**Deferred (ADR 002):** OIDC login/logout, session cookies, CSRF tokens, two-identity cross-user tests (AT-09). See ADR 002 for re-enabling.

## M2 — Hosted text conversation vertical slice

**Status:** implemented 2026-12-02 with a **local** conversation model (ADR 003). Notes: typed turns are enabled for the demo (`ENABLE_TEXT_TURNS`); one exchange at a time per session; the `analyze_reply` job runs the configured analyzer and records telemetry but does **not** persist results yet (placeholder until M4/M6).

**PRD trace:** FR-013–014, FR-110–113, FR-115–116, AT-14.  
**Deliver:** text turn pipeline using a fast hosted `ConversationModel` adapter; configurable role-based model settings; immutable AI turn text; session context composition; usage events; integration tests.

**Tasks**
- Implement `ConversationModel` and provider SDK wrapper with timeout, rate-limit classification, safe retry rules and usage capture.
- Add a `/turns` text-submission mode used internally/in development; P1 public text-only UI can remain deferred.
- Add immutable turn ordering and a bounded conversation context builder (scenario/register/level/history).
- Write job queue implementation and reserve a voice/conversation lane separate from analysis; handle idempotency keys.
- Add model-config override in test environment to prove conversation model is independent from analysis model.

**Exit tests**
- Multi-turn Japanese conversation follows configured scenario, persists turn ordering, and survives reload.
- Identical `client_turn_id`/idempotency replay does not duplicate turns; mismatched retry payload is rejected.
- Analysis adapter unavailable does not prevent text reply.

## M3 — Desktop audio: record → ASR → LLM → TTS → replay

**Status:** implemented 2026-12-02 with **local** ASR (faster-whisper, kotoba-whisper-v2.0) and TTS (VOICEVOX), [ADR 004](adr/004-local-asr-tts-for-mvp-demo.md); decision-gate benchmark recorded there (synthetic speech only). Voice turns upload to `POST /sessions/{id}/turns/voice` (separate from typed `/turns`). Pipeline: `transcribe_turn` → `conversation_reply` → `synthesize_reply` jobs; safe retry per stage via `POST /turns/{id}/retry`. Verified in headless Chromium and Firefox (Playwright, fake microphone); Edge and real microphones not verified.

**PRD trace:** FR-010–014, FR-017–018, FR-112–113, AT-08, AT-12–13, AT-19.  
**Deliver:** microphone UI, safe upload, normalized provider audio, hosted Japanese ASR/TTS adapters, polling turn progress and persisted audio playback.

**Tasks**
- Build `AudioRecorder` with permission, selected mic/default, capture/stop/submit, MIME detection, keyboard shortcuts, progress and errors.
- Validate allowed MIME, size and duration; store audio using `AudioStore` with random private keys and same-origin replay through the API (no public storage URLs).
- Implement `POST /sessions/{id}/turns` multipart and `GET /turns/{id}/events`; `GET /turns/{id}/audio` and AI audio if available.
- Save raw ASR and provisional transcript revision; fast conversation LLM produces AI text and hosted TTS generates corresponding audio.
- Use per-stage timeouts/retries; allow TTS-only retry if text already succeeded; do not duplicate AI turns.
- Instrument queue wait and time to first playable response (initially full utterance TTS).

**Exit tests**
- In current stable desktop Chrome/Firefox/Edge, 1280×720 and 1440×900: record, submit, hear AI, replay user and AI audio, and recover denied mic permissions.
- 30-second fake analysis outage does not prevent ASR→LLM→TTS turn completion.
- A failed provider yields meaningful UI state and a safe retry; no long-lived keys reach client.

**Decision gate:** benchmark providers for Japanese speech quality, latency and estimated cost; do not assume marketing TPS equals end-to-end performance.

## M3.5 — Live conversation (ADR 005)

**PRD trace:** FR-010, FR-014, FR-017, FR-101, FR-117, FR-119 (P0 for the demo per ADR 005); FR-121 (P1, slice 3).
**Deliver:** a conversation that feels live: hands-free turn-taking, then streamed spoken replies.

**Status:** slices 1 (hands-free turns), 2 (streaming replies) and 3 (barge-in) implemented 2026-12-04; slice 4 (prompt `conversation-4`, thinking cue) implemented 2026-12-05; results in ADR 005. Barge-in against real echo is untested; slice 4's prompt change is not yet measured against the live model.

**Slices**
1. **Hands-free turns.** Browser Silero VAD (self-hosted assets); on / mute / end controls with an always-visible mic state; adjustable end-of-turn pause (0.8 / 1.2 / 2.0 s); mic released while a turn is processed or audio plays (half-duplex); utterance uploaded as WAV through the existing voice endpoint; push-to-talk and typing remain.
2. **Streaming replies.** LLM token stream → Japanese sentence segmentation → per-sentence TTS → ordered audio chunks over a live connection; final text and audio persisted once; telemetry for end-of-speech → first audio. Design recorded in ADR 005 before implementation.
3. **Barge-in (FR-121, P1).** Stop playback when the learner speaks; persist only the played part; echo testing with and without headsets.
4. **Conversation polish.** Shorter, more conversational replies (あいづち, follow-up questions), thinking cue.

**Exit tests (slice 1)**
- With a microphone, a learner can hold a multi-turn conversation without pressing a button per turn.
- A mid-sentence pause shorter than the chosen setting does not end the turn.
- The AI's own reply audio never becomes a learner turn (mic released during playback).
- Denied/absent microphone gives the same recovery messages as push-to-talk; ending hands-free releases the mic.

**Exit tests (slice 2)**
- The first sentence of a reply is audible before the whole reply has been generated and synthesized.
- An LLM failure mid-stream leaves no partial reply, chunk or audio object; the learner turn is retryable and the retry regenerates the reply with a new id. A completed reply is never changed by a re-run.
- A TTS failure mid-stream keeps the full reply text, marks the speech failed and offers "Retry speech".
- The live connection resumes after a drop (`Last-Event-ID`) and falls back to polling when it cannot be used; it is not buffered by the Next proxy, Caddy or Tailscale Serve.
- Hands-free keeps the mic released until the last streamed sentence has finished playing.

**Exit tests (slice 3)**
- Speaking over the AI stops its audio; a false start only lowers its volume briefly.
- Only the heard sentences are history for the next reply, marked by a separate note; the full reply text is kept.
- The interrupting utterance is accepted at once (no `turn_in_progress`), and the reply job stops generating.
- An LLM failure or re-run after an interruption completes the heard reply instead of discarding it.
- With barge-in switched off, the slice 1/2 half-duplex behaviour is unchanged.
- Not automatable here: the AI's own voice through speakers does not interrupt it (manual test with and without headphones).

**Exit tests (slice 4)**
- The prompt asks for short in-scene replies (short first sentence, あいづち, questions back not every time, no assistant/teacher behaviour); measured with `scripts/eval_conversation_models.py` (assistant-like phrases, first-sentence length, question rate).
- While the learner waits, a visible thinking indicator with a text equivalent; in hands-free a quiet sound after 1.5 s without reply audio, never during a reply and switchable off.

## M4 — Transcripts, editing, reanalysis races

**PRD trace:** FR-020–025, FR-114, AT-01, AT-06, AT-15, AT-18.  
**Deliver:** untouched ASR text, editable/current transcript, confirmed state, immutable revisions, version-aware analysis job scheduling and stale-result protection.

**Status:** implemented 2026-12-05 with fake providers (no GPU needed). `GET`/`PATCH /turns/{id}/transcript`, migration `0007_analysis_runs`, revision-checked `analyze_reply` (results stored as JSON until M6), `TranscriptEditor` in the conversation. All three exit tests are automated (`backend/tests/test_transcripts.py`). Not done here because their features do not exist yet: invalidating annotated spans (M5) and session summaries (M8); there is no analysis display until M6. Not tried in a real browser.

**Tasks**
- Create `TranscriptEditor` with original/current view, confirm, edit, revert, conflict UI and audio replay.
- Implement `PATCH /turns/{id}/transcript` with expected revision and transactional row lock.
- Add revision snapshot checks at analysis write time. Invalidate annotated spans and summary when text changes.
- Enforce late-worker protection, deduplicated queue entries and job lease recovery.

**Exit tests**
- ASR `友達に映画` corrected to `友達と映画` preserves raw ASR but causes old particle error to disappear from current results.
- Two concurrent edits yield a 409 for stale expected revision; no lost edits.
- An analysis job for revision 1 completing after revision 2 never overwrites revision 2's displayed findings.

## M5 — JMdict lookup, Japanese text annotations and furigana

**PRD trace:** FR-031, FR-050–052, FR-060–061, FR-070–076, FR-080, AT-03–05, AT-10–11.  
**Deliver:** pinned local Jamdict/JMdict SQLite, `DictionaryProvider`, Sudachi tokenization, bounded/code-point annotations, clickable word popovers, dictionary/sources page.

**Status:** implemented 2026-12-05 ([ADR 006](adr/006-jmdict-importer-and-on-demand-tokens.md): own JMdict importer instead of Jamdict; tokens computed per request instead of stored). JMdict 2026-12-06 imported locally; `/dictionary` search page, word lookups with furigana in the conversation, `/sources` attribution. Exit tests automated in `backend/tests/test_dictionary.py` and `frontend/tests/dictionary.test.tsx` (AT-03/04 also against the real JMdict file when present). Not checked in a real browser; the Docker Compose dictionary volume has not been tried.

**Tasks**
- Pin local dictionary dataset, record checksum/version, include legal notices and exact upstream attribution.
- Implement search by Japanese/kana/English and lookup with lemma and reading; return ranked candidates with **all legitimate senses** visible.
- Normalize Sudachi output to exact `[start_cp,end_cp)` text offsets and safe ruby markup; test inflections and punctuation.
- `GET /dictionary/lookup`, `/search`, `/entries/{entry_id}`, `/version`, and `/turns/{id}/tokens` (revision-aware).
- Add lexical reference provenance; distinguish word lookup from model's sense/usage judgment.

**Exit tests**
- 食べました resolves through lemma to 食べる. はし exposes ambiguous interpretations rather than asserting one.
- Furigana can be toggled on kanji; offsets remain correct after transcript editing and for non-BMP Unicode characters.
- Dictionary works with internet access to third-party dictionary websites disabled.
- EDRDG attribution/license/version is visible.

## M6 — Structured Japanese reply analysis with loanword policy

**PRD trace:** FR-032–034, FR-039, FR-064–067, FR-110–114, AT-02, AT-20–23, NFR-08/NFR-13.  
**Deliver:** robust `AnalysisModel`, prompt versioning, Pydantic structured output, grammar/naturalness/register/loanword assessments, source-linked feedback, verification/abstention, background status UI.

**Status (2026-12-05): pipeline implemented on the fake analyzer; quality gate open.** Done: `feedback_items` (migration 0008), lexical candidates from the dictionary, server-side verification and abstention, `GET /turns/{id}/analysis` with `pending/completed/failed/stale`, per-reply feedback panel, OpenAI-compatible analyzer with policy prompt `reply-analysis-prompt-1` (structured JSON, one repair attempt), draft evaluation set `backend/evals/analysis_cases.json` and `scripts/eval_analysis.py` (decisions: TDD §6.4). Exit tests pass on fixtures (`backend/tests/test_analysis.py`, `test_analysis_adapter.py`, `frontend/tests/analysis.test.tsx`). **Not done:** no real analysis model has been run (GPU reserved; model choice pending); the evaluation cases are not native-reviewed; no precision, recall or coverage of a real model has been measured. Fake fixture results say nothing about linguistic quality.

**Tasks**
- Write a versioned Japanese analyzer policy prompt that evaluates correct usage, false corrections, register, semantic fit, and *mandatory English influence* for every learner utterance.
- Separate grammar corrections from naturalness suggestions and contextual loanword recommendations.
- Check for legitimate existing loanwords before flagging an English-looking word. Include dictionary-backed sense IDs only where real entries exist; no “not in JMdict ⇒ wrong” rule.
- Validate spans against the same revision; schema-validate all model responses and bound invalid-output retries.
- Introduce explicit `pending/complete/failed/stale` states and accepted vs abstained feedback.
- Add deterministic fake-model tests and a manually reviewed Japanese evaluation fixture set; document precision, recall, coverage and review method.

**Exit tests**
- Accept natural アプリ and コンビニ; don't flag マンションに住んでいます solely because English *mansion* differs.
- Provide nuanced register guidance for エビデンス versus 証拠 without automatically calling it a grammar error.
- Genuine grammatical mistakes can produce verifiable, meaning-preserving corrections; acceptable variants yield no false negative labels.
- Analysis provider timeout does not alter conversation response; editing a transcript invalidates previous loanword finding.

**Quality gate:** target ≥90% correction precision on agreed native-reviewed benchmark **before broad beta**. Measure and report coverage/recall; do not claim achievement until measured.

## M7 — Four-tab desktop workspace

**Status (2026-12-06): implemented on the fake analyzer and fixture dictionary.** Two-column workspace, reply selector (select + Prev/Next), ARIA tabs (arrows/Home/End), Reply Analysis (recording, transcript editor, furigana and word inspector, numbered finding markers linked both ways), Conversation Analysis (facts, verified counts by category with links, ≤3 practice areas), Vocabulary and Grammar with whole-session / selected-reply scope; new read endpoints `GET /sessions/{id}/analyses|vocabulary|grammar` and rule-based grammar patterns (TDD §6.5). Exit tests automated in `frontend/tests/workspace.test.tsx` (including an axe-core scan of each tab in jsdom, colour contrast excluded) and `backend/tests/test_session_insights.py`. Checked in headless Chromium at 1280×720 and 1440×900 (no horizontal overflow; screenshots reviewed). **Not done:** manual keyboard-only pass in real Chrome, Firefox and Edge; colour-contrast check in a real browser; no written conversation summary, topics or conversational-ability descriptions (M8 summary job); content quality depends on the analysis model, which is still the fixture analyzer.

**PRD trace:** §3, FR-018, FR-030–039, FR-040–043, FR-050–052, FR-060–061, NFR-06/NFR-12.  
**Deliver:** Conversation Analysis, Reply Analysis, Vocabulary, Grammar tabs; left conversation/turn selection and right context-sensitive analysis; linked spans, transcript editor, pending states.

**Tasks**
- Build accessible tablist and reply selector with consistent selected state across panels.
- Reply Analysis includes source audio, editable transcript, safe ruby, word inspector, explicit grammar/naturalness/register/loanword assessment and optional alternatives.
- Vocabulary and Grammar support entire-session and selected-reply scopes; facts link to source replies.
- Conversation Analysis shows supported summary, per-category recurring findings, counts and max three recommendations.
- Design at 1280×720 and 1440×900, scrolling instead of clipping, visible keyboard focus, no touchscreen dependency.

**Exit tests**
- Clicking a conversation weakness opens precisely the associated reply with the matching annotation selected.
- Switching scope updates vocabulary and grammar results without mixing unrelated replies.
- All primary actions pass manual keyboard-only and automated accessibility smoke checks.

## M8 — Session aggregates, history, export and deletion

**PRD trace:** FR-024, FR-040–043, FR-100–102, FR-120, AT-06, AT-15 (AT-09 deferred, ADR 002).  
**Deliver:** asynchronously generated conversation-level summary, verified counts, revision snapshot hash, reopenable session history, JSON export and recoverable deletion with audio purge.

**Tasks**
- Enqueue summaries when sessions end; allow partial/pending state if analysis is incomplete.
- Store source IDs + hashes; ensure summary job verifies current revision and findings before activation.
- Count only verified corrections and separate loanword usage from grammar issues; no automatic fluency percentage.
- Implement export that clearly separates raw ASR, confirmed revisions, AI suggestions and model/dictionary provenance.
- Implement deletion tombstone and retryable object removal (learner recordings, reply audio **and each streamed sentence's audio in `reply_chunks`**, ADR 005); keep owner-scoped queries and document retention/backup semantics.

**Exit tests**
- Reanalyzing a corrected early reply updates counts, links, and session summary without including stale findings.
- Deleting a session removes it from account access and deletes private audio through tracked cleanup.
- Exported JSON preserves provenance and annotations for selected revision.

**Status (2026-12-06): implemented on the fake analyzer.** Migration `0009_session_summaries_deletion`; summary job `summarize_session` keyed by a snapshot hash, `GET /sessions/{id}/summary` (+ `/summary/retry`), `GET /sessions/{id}/export`, `DELETE /sessions/{id}` with the `purge_session` job; summary, export link and delete in the workspace (TDD §6.6). All three exit tests are automated (`backend/tests/test_session_summary.py::test_correcting_an_early_reply_refreshes_counts_links_and_summary`, `backend/tests/test_deletion_export.py`), plus frontend tests in `frontend/tests/workspace.test.tsx`. **Not done:** the summary has only been produced by the fixture analyzer; the real-model prompt (`session-summary-prompt-1`) is tested against a mocked HTTP server only, so FR-040's "does not invent topics" is unverified for a real model (M6/M9 quality gate). History is the existing session list (no search or filters). No in-browser check of the new controls beyond jsdom tests.

## M9 — Release hardening and model selection

**PRD trace:** NFR-01–13; AT-01–23; §12 risks.  
**Deliver:** documented deploy/runbook, provider comparison results, privacy notice, usage/cost reporting, failure drills, database backup/restore trial, full acceptance results.

**Tasks**
- Run cross-browser/manual audio matrix and responsive desktop verification.
- Evaluate Japanese examples with qualified reviewers; compute correction precision, recall, coverage, lexical false-positive rate, and conversational naturalness qualitative ratings.
- Benchmark end-of-utterance to first audible response, p50/p95 per stage, and true per-session API costs; update engineering targets if unjustified.
- Simulate ASR/LLM/TTS timeout/rate-limit; ensure analysis failure does not block replies. Verify queue restart/lease recovery.
- Review the `Origin` check, demo exposure (localhost/private network or basic_auth gate; ADR 002), log redaction, TLS, private storage, delete/export, data processor disclosures and JMdict licensing.
- Document launch restrictions if a quality gate has not passed; don't misrepresent readiness.

**Exit tests**
- Every P0 PRD requirement is linked to a passing acceptance test or explicitly recorded unresolved release blocker.
- A clean deployment from secrets/config + migrations works, and restoring from backup is tested.
- Provider latency/cost and feedback quality decisions are recorded with dates, versions and test conditions.

---

### M9 analysis-model selection — first results (2026-12-07)

**Conditions.** Ollama on one RTX 5070 Ti (16 GB), `qwen3.5:9b` Q4_K_M with `num_ctx` 8192
(`tools/ollama/analysis.Modelfile`, `make analysis-model`), temperature 0, `json_schema` output,
real JMdict 2026-12-06, reply-analysis prompt as of this date. Harness `backend/scripts/eval_analysis.py` on
`backend/evals/analysis_cases.json`: **58 draft cases, 22 planted errors, not native-reviewed**,
so these are development signals, not the NFR-08 precision measurement. Reports in
`.data/evals/analysis-20261207T172320` (thinking off) and `…T175738` (thinking on).

| | Thinking off (`reasoning_effort: none`) | Thinking on (default) |
| --- | --- | --- |
| Planted errors flagged | 16/22 | 17/22 |
| …with an acceptable fix | 15 (one wrong: じゃなかったのです) | 17 (one fix also changed 部長、 to 部長と) |
| Flags on words that must not be flagged | 0 | 0 |
| Completed | 58/58 | 58/58 |
| Seconds per reply (p50 / p95 / max) | 3.6 / 9.7 / 13.6 | 37.8 / 58.5 / 65.6 |

**Explanations are not scored by the harness** and were the deciding factor. Reading a sample:
with thinking off, explanations and assessment rationales stated false grammar (「見ました」 needs
です; 「面白いです」 is ungrammatical; 会う "requires と") in two of two live analyses and three of
five sampled eval explanations. With thinking on, the same items were explained correctly.

**Decision (demo):** `qwen3.5-9b-ctx8k` with thinking on (`ANALYSIS_MAX_TOKENS=6000`,
`ANALYSIS_TIMEOUT_SECONDS=150`, `JOB_LEASE_SECONDS=180`). Thinking off is not used: wrong
explanations are worse than late ones.

**Live check (same day):** with the conversation model (`qwen2.5:7b-instruct`) and Whisper on the
same GPU, both LLMs fit only with the conversation model 24% on CPU; replies still took 0.9–1.5 s
while analyses ran. Analyses run one at a time, so feedback for three quick turns arrived 48 s,
105 s and 127 s after the replies: a backlog in fast conversations.

**Open:** native review of the cases and of explanations (needed for any precision figure);
consistent misses on particles in context (友達に見ました with thinking on, 静かくない,
寒いやった in a Kansai sentence); duplicate findings across categories; feedback latency
(options: a smaller or faster analysis model, analysis concurrency 2, or a second GPU); no other
analysis models compared yet (would need downloads).

**Superseded (same day) by [ADR 010](adr/010-gemma4-single-local-model.md):** all LLM roles now
run on `gemma4-12b-ctx8k` with thinking off. On 66 draft cases it flagged 23/25 planted errors
against qwen3.5's 19/25 (both thinking off), with 6 false flags against 4, at 2.1 s p50 per reply.
Its thinking-off explanations were mostly correct on reading (two of about 25 partly wrong), unlike
qwen3.5's. Thinking-on qwen3.5 also truncated a conversation summary by spending its 6000-token
budget on reasoning.

### Kansai adapter `style-kansai-v1` (2026-12-10, ADR 007)

The first speaking-style adapter, made quickly for the demo. `backend/scripts/dialect_dpo.py` has
the base model answer 110 prompts; 106 replies were rewritten in Osaka speech and trained with DPO
(96 pairs, 10 held out; held-out loss 0.063). **The rewrites were written by an AI assistant and not
checked by a Kansai speaker.**

On 20 new prompts, three replies each, both with the Kansai instruction in the prompt:

| | Prompt only | With the adapter |
|---|---|---|
| Sentences with a dialect form | 39% | 68% |
| Sentences with a clearly standard form | 3% | 2% |
| Replies free of mechanical faults | 93% | 97% |

The adapter also keeps polite speech for customers and strangers, where the prompt alone drifted
to friend-speech. Seen when reading: some Kyoto or old-fashioned forms (よろしおすえ, ～ですな)
from young speakers. Word matching measures how much dialect there is, not whether it is right.

### Tsugaru adapter `style-tsugaru-v1` (2026-12-10, ADR 007)

Same data method as Kansai (`dialect_dpo.py --style tsugaru`): 120 rewrites, 110 for training and 10
held out. **Written by an AI assistant, not checked by a Tsugaru speaker.**

- **DPO failed.** Held-out loss reached 0.001, but the chosen replies stayed improbable and the adapter
  wrote gibberish. The base model hardly knows the dialect, so preferring one reply over another
  did not teach it. The dialect word count still *rose* (57% to 72%): always read the replies.
- **Imitation training worked** (`training/train_style_sft.py`, chosen replies only). Held-out
  loss per token went from 5.6 to 1.55; epoch 3 of 5 was kept.
- **Strength 60%**, built into the file by exporting with `lora_alpha` 9.6 instead of 16. At full
  strength there were more invented words.

On 20 new prompts, three replies each, dialect instruction in the prompt in both cases:

| | Prompt only | Adapter, 100% | Adapter, 60% |
|---|---|---|---|
| Sentences with a dialect form | 48% | 81% | 74% |
| Replies with a clearly standard form | 22% | 2% | 0% |
| Replies free of mechanical faults | 85% | 90% | 92% |

**Known faults:** some replies still contain an invented word or do not quite make sense.
Speech uses the normal VOICEVOX voice, with standard intonation.

### Beginner and dialect adapters together (2026-12-10)

By default a style replaces the level adapter (ADR 013). `CONVERSATION_BLEND_ADAPTERS=true` keeps both
on; it is set for the demo as a feature to show, not because it measured better. Running both at full strength, at beginner level, on 20
prompts with three replies each:

| | Kansai alone | Kansai + beginner | Tsugaru alone | Tsugaru + beginner |
|---|---|---|---|---|
| Sentences with a dialect form | 57% | 63% | 70% | 75% |
| Characters per sentence | 16.5 | 16.2 | 13.9 | 14.0 |
| Kanji words outside the beginner list, per reply | 0.67 | 0.42 | 0.57 | 0.40 |

The dialect survives, but the gain in simplicity is within chance (95% intervals for the last row:
-0.52 to +0.02 and -0.37 to +0.03), and sentences are no shorter. The blended Kansai replies also
read odder (「のんびりしてはりますわ」 about oneself). Half strengths weakened Kansai (47-52%).
A beginner dialect adapter would need simple dialect examples to train on.

### Scene narration (2026-12-10, ADR 014, FR-019)

See the ADR for the design and what was tried.

### Reply-analysis prompt 5: unpunctuated speech (2026-12-10)

**Why.** The speech model usually writes no 。 or 、, so two spoken sentences arrive as one line, and
the analysis reported them as run-on sentences under grammar. Prompt 4 excused punctuation only
under naturalness.

**Change** (`reply-analysis-prompt-5`): a rule before the categories says to split the transcript into
sentences and judge each one; a missing break is never an issue. Three examples were added. The
transcript itself is not changed. `large-v3-turbo` was considered instead: on 14 real recordings it
added more punctuation, but not reliably, and it dropped fillers and a repeated word.

**Measured** on llama-server, one run each. The two new draft sets (`analysis_cases_speech`, used for
tuning, and `analysis_cases_speech_holdout`) hold unpunctuated replies, written by an AI assistant
and **not native-reviewed**. Prompt 4 → 5:

| Set | Correct replies flagged | Errors found |
| --- | --- | --- |
| Speech (tuning) | 11 → 2 of 14 | 8 → 9 of 10 |
| Speech holdout | 8 → 2 of 10 | 7 → 7 of 8 |
| Original 66 | 1 → 1 | 21 → 22 of 25 |
| dev2 | 1 → 1 of 37 | 14 → 13 of 16 |
| Holdout | 3 → 2 of 37 | 15 → 14 of 16 |

On ordinary replies one error fewer was found over the three sets (49 against 50 of 57), which is
within the variation between runs.

### Beginner adapter served by llama-server (2026-12-10, ADR 013)

Beginner sessions in standard Japanese are answered with the `level-beginner-v3` adapter; every
other request uses the plain model. `make llama-server` starts the server, and
`app/providers/chat_client.py` states every adapter's strength on every request. No migration and no
API change; a reply's `model_id` names its adapter. Checks and numbers are in the ADR. Not yet done:
a spoken session in the browser.

### Replies no longer wait behind analysis (2026-12-10)

**Why.** One local model serves every role, and the server answers one request at a time. A turn's
reply and its analysis are queued together, so the analysis usually reached the model first and the
reply waited for it. This broke the rule that replies never wait for analysis (FR-113).

**Change** (`app/jobs/hold.py`, `queue.py`, `runner.py`; no migration). While a turn is being
transcribed or answered, analysis, title, summary and objectives jobs on the conversation model's
server are not started, and a running one is stopped and redone later without using an attempt.
After being due for `WORKER_REPLY_HOLD_SECONDS` (30; 0 = off) a job stops giving way. Roles on
another server are unaffected. Scene-manager updates do not give way: the next reply needs them.

**Measured** through the real API and worker on Ollama, Gemma 4 12B, RTX 5070 Ti; 10 typed turns
per row, one run each, fake TTS, first turn excluded from reply times. The gap runs from the end of
one reply job to the next message. Times are medians, off → on.

| Gap before the next message | Message to first sentence written | Feedback ready |
| --- | --- | --- |
| Until feedback is done | 3.4 → 0.6 s | 2.9 → 4.9 s |
| 6 s | 3.8 → 0.7 s | 3.2 → 5.0 s |
| 4.5 s | 3.5 → 0.7 s | 2.9 → 14.3 s |
| 3 s | 4.1 → 0.7 s | 3.5 → 24.4 s |
| 0.5 s (stress) | 4.5 → 0.9 s | 7.9 → 24.4 s |

**Known limits.** Feedback comes later, and much later when turns follow each other within about
5 s, because stopped analyses start over. A job past the 30 s limit can still delay a reply. Not
measured: a spoken session in the browser, or restaurant sessions, where a scene update can still
be running when the next reply starts.

### Reply-analysis prompt 4: fewer false flags (2026-12-10)

**Why.** On 37 new correct sentences, prompt 3 flagged 8. Nearly all were naturalness suggestions
whose own explanation said the original was fine (お水、もらえますか → いただけますか, 兄は → 私の兄は).

**Change** (`reply-analysis-prompt-4`): report a naturalness item only if a native speaker would not
say the sentence as it is; never for a fuller or more polite version, punctuation or kanji/kana;
the scenario does not decide tense or facts; an English word in Latin letters is a correction; nine
short examples, none of them an evaluation case.

**Conditions.** Gemma 4 12B Q4_K_M, thinking off, temperature 0, real JMdict. Three draft sets in
`backend/evals/`, written by the developer and an AI assistant, **not native-reviewed**:
`analysis_cases` (66), `analysis_cases_dev2` (53) and `analysis_cases_holdout` (53). Prompts were
tuned on the first two. The choice between two candidates was fixed by a rule on those before the
holdout was run. Do not tune on the holdout; it has now been read once.

| | Ollama (used by the app): prompt 3 → 4 | llama-server: prompt 3 → 4 |
| --- | --- | --- |
| Holdout: correct sentences flagged (of 37) | 5 → **2** | 5 → **3** |
| Holdout: planted errors found (of 16) | 14 → 14 | 16 → 15 |
| Tuning set: correct sentences flagged (of 37) | 8 → 1 | 7 → 1 |
| Tuning set: planted errors found (of 16) | 13 (1 case failed) → 16 | 13 → 15 |
| Original 66: cases flagged | 4–5 → 1 | 2 → 1 |
| Original 66: planted errors found (of 25) | 23 → 23 | 22 → 22 |

Reports: `.data/evals/analysis-20261210T*`. Median time per reply on Ollama fell from 1.9 s to 1.3 s.

**Still wrong:** 注文いいですか and ドタキャン flagged (the second is debatable); the particle error in
電気が消してください missed while the polite request was "corrected"; 寒いやった in a Kansai sentence
missed. An analysis LoRA adapter was considered and not pursued: the remaining errors are few and
varied. These are development signals, not the NFR-08 precision figure, which still needs native review.

### Conversation-first interface (2026-12-10, ADR 015, FR-018)

Frontend only; no API, migration or prompt change. New app shell with Home, Practice, History,
Dictionary and Settings; light and dark themes; live screen with partner, transcript and one
microphone button; ended sessions open as a review. Fixed along the way: in the running app, Esc
in a menu, the dictionary popup or a transcript edit also stopped a hands-free conversation
(React listens on the document there, so `stopPropagation` had no effect).

Checked in headless Chromium against the real services: one spoken turn through a fake microphone
(listening → hearing → thinking → speaking → listening), mute, options, typing, replay, feedback,
dictionary, ending and the review; every page at 1280 × 720 and 1440 × 900 or smaller sizes down
to 320 px without sideways scrolling; axe in both themes, with one known rule left
(`label-content-name-mismatch`: a word's accessible name leaves out its furigana on purpose).
**Not checked:** Firefox and Edge, a real screen reader, 200 % text zoom, high contrast mode, a
Japanese input method in the new typing box, and phones.

### Laughter (2026-12-10)

VOICEVOX read 笑 as "warai" and w as "double-u". Laughter marks are now spoken as a laugh and the
robot has a laughing pose (TDD §5). Backend speech text and frontend display only; no API,
migration or prompt change. 草 is not treated as laughter, because it can also mean grass.

### New reply after a correction (2026-12-10, ADR 016, FR-021)

Correcting the latest turn after the partner has answered now offers "Get a new reply" or "Keep this
one". Migration `0015_answered_revision`; new endpoint `regenerateReply`; `Turn.answered_text`.
Earlier turns are not offered one, because the conversation has already gone on from that reply.

### Knowing the partner (2026-12-10, ADR 012 amendment)

The partner's name and a short description are shown: from the start for friends and colleagues,
once they have said it for strangers. `SessionScene.partner`; prompt `conversation-9`; no migration.

### The learner's own scene (2026-12-10, ADR 017)

Optional situation, partner description, name and "know each other / have never met" in the session
setup. Migration `0016_session_setup`; `SessionCreate.setup` and `Session.setup`; prompts
`conversation-10`, `reply-analysis-prompt-7`, `scene-manager-prompt-3` and `objectives-prompt-3`. Their
instructions are unchanged when no scene is described.

### The partner may speak first (2026-12-10, ADR 018)

"Who speaks first?" in the session setup. Migration `0017_partner_opening`; `SessionCreate.first_speaker`;
voice-lane job `open_conversation`.

### A voice for the partner (2026-12-10, ADR 019)

A step before the conversation proposes a voice that fits the partner; the learner can hear and change it.
Migration `0018_partner_voice`; scene-lane job `cast_voice` (`voice-casting-prompt-1`) for described partners.

### Business speaking style (2026-12-10, ADR 020)

Available without an adapter: prompt `conversation-11` with business instructions and examples; the beginner
adapter is off in this style. Not yet reviewed by a Japanese speaker.

### Close friend speaking style (2026-12-10, ADR 021)

Available without an adapter: prompt `conversation-12`, opinions on any subject. Adult subjects only if
the deployment turns on `ADULT_CONTENT` (off by default, ADR 047) and never if anyone may be under 18.
Not yet reviewed by a Japanese speaker.

### Setting in the sidebar (2026-12-10, ADR 022)

The scene manager keeps where the learner and the partner are; the sidebar shows it and the partner is told.
No migration.

### Asking before going somewhere (2026-12-10, ADR 023)

The scene manager notices a suggestion to go somewhere; the learner chooses "Go there" or "Stay here". No migration.

### Partner actions (2026-12-10, ADR 024)

What the partner does is written from what they just said and shown where events are; events have 16 ideas per
scenario. No migration.

### Scene lines in English (2026-12-11, ADR 025)

Beginners can show narrated lines in English with a switch next to Furigana. No migration.

### About the learner (2026-12-11, ADR 026)

The learner may give their name and a short background at setup; partners who know them are told, and so is the
feedback. No migration.

### Group scenes, experimental (2026-12-11, ADR 027)

Opt-in: the learner's friend joins, written by the same model and spoken in a second voice. No migration.

### Reply translation (2026-12-11, ADR 028)

An "English" button under each AI reply; made on request by the analysis model and kept with the reply. Migration
`0019_reply_translation`.

### Study page and flashcards, milestone 1: vocabulary (2026-12-11, ADR 032; FR-053, part of FR-090)

A Study page (lists, words, flashcards on an FSRS schedule), "Words to practise" after a session (suggested by
the analysis model, kept only if said in the session and found in JMdict, with the dictionary's meaning), and
Save on every dictionary sense. Migration `0020_study`.

- [x] **Milestone 2 (2026-12-11, ADR 033; FR-062/063):** grammar catalogue (33 points), grammar lists, grammar
  points suggested after a session, and drills: the model writes fill-in-the-blank and "say this" exercises,
  checked by the server before they are shown; an exact match passes at once, other answers are judged by the
  analysis model (valid alternatives accepted), and the learner can overrule the verdict. Migration
  `0021_study_drills`. Flashcards can show furigana before the answer.

### Slash commands (2026-12-11, ADR 029)

`/scene`, `/suggest`, `/say`, `/english`, `/replay`, `/end` and `/help` in the typed box, and the same in an
Actions menu beside Options. No migration.

### The learner's own actions (2026-12-11, ADR 034)

- [x] `/do <what you do>` and "Do something…" in the Actions menu: the scene manager says how it turns out, and
  anything left to luck comes from the server's draws (coin, dice, percent), checked against the stated odds.
- [x] Then the partner decides whether to react aloud at once or let the learner speak (migration
  `0023_partner_reactions`).

- [x] The partner's own actions may have an outcome left to luck, and the server, not the model, picks
  it: the model gives honest odds and both lines without seeing the draw (ADR 034 revision).

### Nudging the partner (2026-12-14, ADR 037)

- [x] `/poke` and "Nudge your partner" in the Actions menu: the partner does something that suits
  the moment, first anything they said they would do; then they may say something with it.
- [x] Partner actions in the background may also show what the line says they are doing right now.

### Partner memory (2026-12-15, ADR 041)

- [x] `EmbeddingModel` (OpenAI-compatible `/v1/embeddings`; fake for tests), `memory_items` (migration
  0026), background `embed_memory` jobs, bounded recall on the reply path, long-term recall for
  partners who know the learner, retrieval eval with a holdout, live A/B.
- [ ] A way for the learner to see and delete memories; contradiction handling.

### Circuit breakers (2026-12-15, ADR 040)

- [x] One breaker per service address in the HTTP transport; background jobs wait for an open breaker
  without spending attempts; states on `/health/ready`. Live check: analysis model unreachable.

### Consequences (2026-12-15, ADR 039)

- [x] `/do` may allow misdeeds; what follows becomes an open thread, the partner may act on it at once,
  and later events carry it on.

### Longer memory, summaries that fit, and a thinking partner (2026-12-15, ADR 038)

- [x] The partner's history is a character budget, not 20 turns, moved in blocks of ten.
- [x] The session summary's input is shrunk to a budget, and a refused request is retried at half size.
- [x] Preference "Let your partner think before replying" (migration `0025_partner_thinks`), offered when
  `CONVERSATION_THINKING_EFFORT` is set.
- [ ] Later, only if sessions outgrow the budget: a running memory note of the older part of the talk.

### Place backdrops (2026-12-14, ADR 022 revision)

- [x] The robot stands in front of a picture of where the partner is (17 kinds, matched by name).

### Storytelling (2026-12-14, ADR 036)

- [x] A "Tell a story" scenario: topic or a random idea, a listening partner, no scene events, and a
  story review after the session (told again, tips with verified quotes). Migration `0024_story_reviews`.

### Scene events that fit (2026-12-14, ADR 014 revision)

- [x] Events use ideas as suggestions, must fit the place, and stay away from serious talk.

### Grammar goals (2026-12-11, ADR 035, in progress)

- [x] Backend: goals chosen at the start, met by the detector, hinted to the partner, counted as a
  review at the end (migration `0022_grammar_goals`).
- [ ] Frontend: goal picker on the New session form and a goals checklist; ADR 035.

### Style-Bert-VITS2 voices (2026-12-11, experimental, ADR 031)

A second local TTS engine beside VOICEVOX, on with `SBV2_BASE_URL`; one voice so far (JVNV F1).

- [ ] **TODO (owner):** listen to and review the voices (VOICEVOX's and Style-Bert-VITS2's), decide which to
  keep or add (JVNV F2, M1, M2), and whether replies should be spoken with feeling.
- [ ] **Back burner (owner):** learner pronunciation practice. Needs a PRD revision first (pronunciation and
  pitch-accent evaluation are out of scope today). Idea discussed 2026-12-11: a shadowing mode (the partner
  says a line, the learner repeats it) showing whether ASR understood it and the learner's pitch curve over the
  model voice's, with no scores; sound-by-sound checks only later, after validation on real recordings.

### Scene folds away on narrow screens (2026-12-11)

Under 900 px wide, the setting, the learner's scene, objectives and menu fold behind a "Scene" button in the
partner's row, closed by default, so the conversation has room. Wider screens are unchanged (desktop first).

### The partner's feeling (2026-12-11, ADR 030)

The scene job judges how the partner feels after each reply; the robot's face shows it. No migration.

### Dictionary in the session (2026-12-11)

A Dictionary button beside Feedback opens its own side panel with the same JMdict search as the Dictionary page
(FR-052), so the learner need not leave the conversation. It replaces the Analysis panel while open (one side
panel at a time) and is not one of the four analysis tabs. A search is kept while the panel is closed. No backend
change.

## Follow-on milestones (P1/P2, not MVP blockers)

- **P1-A:** feedback disputes, independent recheck and dispute audit trail (FR-036/038, FR-091).
- **P1-B:** saved vocabulary/expression/grammar examples, curated grammar catalog, review history (FR-037, FR-053–054, FR-062–063, FR-090).
- **P1-C:** phrase-aware streaming TTS, local voice activity detection, optional text input, playback rate and configurable audio retention (FR-015–016, FR-103–104, FR-117/119).
- **P1-D:** richer session-level conversational observations and targeted follow-ups (FR-044–046, FR-068–069).
- **P2:** WebRTC/native speech-to-speech transport adapter, provider self-hosting experiments and optional smartphone experience; no pronunciation/mora/pitch scoring without a new scoped PRD.

## Milestone handoff template

```text
Milestone: M__
PRD IDs: ...
Decisions/assumptions: ...
Files/modules added: ...
Migration(s): ...
API contract change(s): ...
Tests actually run (command and result): ...
Manual checks: ...
Known gaps/blockers: ...
Next smallest action: ...
```

## PRD acceptance trace examples

| PRD scenario | Primary milestone | Test location when code exists |
|---|---|---|
| AT-01: misrecognized particle corrected | M4 + M6 | `tests/integration/test_revision_invalidation.py` |
| AT-03: 食べました → 食べる | M5 | `backend/tests/test_dictionary_lookup.py` |
| AT-09: owner isolation — deferred (ADR 002) | when auth is re-enabled | `tests/integration/test_access_control.py` |
| AT-13: 30-second analyzer outage | M3 + M6 | `tests/integration/test_nonblocking_analysis.py` |
| AT-18: idempotent turn retry | M2 + M3 | `tests/integration/test_turn_idempotency.py` |
| AT-19: desktop controls | M3 + M7 | `frontend/tests/desktop-flow.spec.ts` |
| AT-20–23: contextual English influence | M6 | `tests/evaluations/loanword_cases.jsonl` |

File paths in this table are **suggested future test paths**. This package contains documentation, not an implementation or passing test suite.
