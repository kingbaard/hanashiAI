# ADR 005 — Prioritize live, hands-free conversation before M4

**Status:** Accepted · **Date:** 2026-12-04 · **Amends:** PRD FR-117/FR-119 priority (P1 → P0 for the MVP demo), adds FR-121 (P1); IMPLEMENTATION_PLAN (new milestone M3.5 before M4); TDD §"Turn events" (streaming no longer out of scope)

## Context

After M3 the conversation works but feels segmented: the learner presses Record and Stop on
every turn, and nothing is heard until the whole reply has been generated, then fully
synthesized, then found by 500 ms polling (about 1.6 s from Stop to reply audio on a warm run,
ADR 004). The product owner wants the conversation to feel like the voice modes of general
assistants (talk, pause, hear a reply) and ranks that above transcript editing and analysis.

The PRD already describes the pieces as P1: local voice activity detection with a manual
fallback (FR-119) and phrase-level streaming of text and TTS (FR-117), behind a replaceable voice
transport (FR-118).

## Decision

1. **A new milestone, M3.5 "Live conversation", comes before M4.** FR-119 and FR-117 become P0
   for the MVP demo. It is delivered in slices, each usable on its own:
   1. **Hands-free turns** (FR-119): an always-on microphone with on/mute/end controls; the
      browser detects the end of the learner's turn and sends it automatically. Push-to-talk
      stays as the manual fallback, typed turns stay available.
   2. **Streaming replies** (FR-117): the reply is streamed from the LLM, cut at Japanese sentence
      boundaries, synthesized and played sentence by sentence over a live connection instead of
      polling. Measure end-of-speech → first audible reply.
   3. **Barge-in** (new **FR-121, P1**): if the learner starts speaking while the AI speaks,
      playback stops and only what was played is kept as the AI turn. Deferred until slices 1–2
      have been used, because echo (the AI's voice reaching the microphone) makes it the riskiest.
   4. **Conversational style and timing polish**: short replies, あいづち, questions back.
2. **Slice 1 design.**
   - **Silero VAD in the browser** via `@ricky0123/vad-web` (ISC; ONNX Runtime Web, MIT; Silero
     VAD v5 model, MIT). Model, worklet and WebAssembly files are **copied from `node_modules` and
     served by this app** (`public/vad/`, generated at build time), not fetched from a CDN: the
     audio never leaves the browser for VAD, and the app works without third-party sites.
   - **Half-duplex until barge-in.** The microphone is released (browser mic indicator off) while
     a turn is being processed and while any turn audio plays, so the AI's voice cannot be heard
     as a learner turn. It reopens when the reply audio ends.
   - **Patient end-of-turn by default.** Learners pause mid-sentence, so the silence that ends a
     turn is a learner setting: short 0.8 s, normal 1.2 s (default), long 2.0 s.
   - **Upload unchanged.** The detected utterance (16 kHz mono, with 0.8 s of audio before speech
     onset) is encoded as 16-bit PCM WAV and sent to the existing
     `POST /sessions/{id}/turns/voice` with the same idempotency rules. The stored original is
     that WAV. No API change.
   - The FR-101 notice still appears before the first recording, whichever mode starts it.
3. **No speech-to-speech model.** Hosted realtime APIs or local full-duplex models (e.g.
   J-Moshi) would feel most natural but do not yield an exact, independently produced transcript
   of what the learner said; they tend to "understand" mistakes away. The transcript is the input
   to all feedback, so ASR stays a separate step (it takes ~130 ms per utterance, ADR 004).
4. **Unchanged invariants.** Analysis stays asynchronous and never delays the reply; every learner
   and AI turn is persisted once; retries reuse client ids. For slice 2 the live reply will be
   delivered over a streaming connection rather than the job queue; its persistence and
   idempotency design will be recorded in this ADR before implementation.

## Slice 2 design — streaming replies (decided 2026-12-04)

Where the time goes today (slice 1 telemetry): the worker polls for jobs every 0.5 s (~190 ms
median wait before ASR); the reply waits for the whole LLM answer, then for TTS of the whole
answer, then for the browser's next 500 ms poll.

1. **Streaming stays inside the durable worker job**, not a request handler. The
   `conversation_reply` job streams the LLM answer (OpenAI-compatible `stream: true`), cuts it into
   sentences, and synthesizes each sentence while the LLM continues. Every sentence is persisted
   as it completes (text first, then its audio), so the existing guarantees hold: leases, bounded
   retries, typed errors, idempotent re-runs, analysis on its own lane. A request-scoped stream
   would save little (the stages already run back-to-back) and would lose a reply if the
   browser disconnected.
2. **Sentences.** Split after 。！？!?… and line breaks (keeping closing 」』）), never inside a
   word; a run-on sentence longer than ~60 characters is split at its last 、. `<think>` blocks of
   reasoning models are removed from the stream before splitting.
3. **Storage.** A new `reply_chunks` table: (assistant turn, seq) → sentence text, audio object,
   duration. The assistant turn's `ai_text` is the concatenation of its chunk texts, so the text
   always equals what is spoken (FR-012). When all chunks are synthesized, the WAV chunks are
   concatenated into the turn's single reply audio (replay, export and retention unchanged); if
   that is not possible the full text is synthesized once more.
4. **Lifecycle of a streaming reply.** The assistant turn is created when streaming starts with
   status `processing` and becomes immutable when its text is complete (`completed`). If the LLM
   fails or the job is re-run mid-stream, the incomplete assistant turn and its chunks (and their
   audio objects) are deleted and the job regenerates a new one with a new id; completed replies
   are never touched. The browser drops playback of a reply id that disappears. If TTS fails
   mid-stream, the text is still completed, the reply audio is marked `failed`, and the existing
   "Retry speech" re-synthesizes the full text.
5. **Delivery.** `GET /api/v1/turns/{id}/stream` (Server-Sent Events, owner-checked) sends
   `turn` and `reply` snapshots when they change, a `chunk` event when a sentence's audio is
   ready (`id: <reply_id>:<seq>`, so a reconnect with `Last-Event-ID` resumes), and `done`. The
   server reads the database every 100 ms per open stream with short transactions (adequate for
   the demo; LISTEN/NOTIFY can replace it). Polling `/events` remains the fallback.
6. **Playback.** The browser decodes each chunk and schedules it back-to-back with the Web Audio
   API on an audio context unlocked by the learner's own click or key press. Hands-free keeps the
   microphone released until the stream is done and the last chunk has finished playing.
7. **Worker wake-up.** Enqueueing a job sends `NOTIFY hanashi_jobs` in the same transaction; idle
   workers `LISTEN` and claim at once instead of waiting for the next poll. Polling remains as
   the fallback.
8. **Telemetry.** New `turn` events `accepted_to_first_audio` (server: upload accepted → first
   sentence audio stored), plus per-sentence TTS events. Browser-side end-of-speech → first
   audible sound is measured in the end-to-end test.

## Consequences

- M4–M9 move back one slot; their scope is unchanged.
- An always-open microphone is a privacy-visible state: the UI must always show whether the mic
  is listening, muted or released, and ending the conversation releases it.
- Background noise can start turns. The VAD discards very short sounds (< 0.4 s); noise that is
  sent anyway is answered as "No speech was recognized" by the ASR stage, as today.
- WAV uploads are larger than Opus (about 32 kB/s; a 60 s turn is ~1.9 MB, under the 10 MB limit).
- Autoplay restrictions on some mobile browsers may block automatic playback; the reply then
  shows its player and listening resumes. (The product remains desktop-first.)
- About 17 MB of VAD/ONNX assets (15 MB WebAssembly runtime, 2.3 MB model) are served from
  `/vad/`; they load only when hands-free starts. The JavaScript bundle does not include them.
- The turn list now scrolls with the page and the input controls stay pinned to the bottom of the
  conversation, so the microphone state is visible at 1280×720.

## Slice 1 results — 2026-12-04

Production build (`next build`, standalone server) against the real local Whisper, Ollama
(qwen2.5:7b-instruct) and VOICEVOX; headless browsers via Playwright at 1280×720.

- **Chromium**, fake microphone looping a VOICEVOX recording of a learner sentence with a mistake
  (「…友達**に**映画を見ました。おすすめの料理は何ですか。」, with a short pause between the sentences):
  after one click on "Start conversation", two full exchanges ran with no further input. The
  in-sentence pause did not split the turn; the transcript kept the particle mistake. No upload
  started while AI audio played. Replies autoplayed under the default autoplay policy (the start
  click counts as user activation). No console errors.
- Upload → reply audio starting, measured in the page: 1.56 s and 1.04 s (an earlier cold run:
  3.08 s). This excludes the end-of-turn pause itself (1.2 s by default), which is added on top.
  Server telemetry for the 6 hands-free turns: ASR p50 144 ms, LLM p50 296 ms (max 1.5 s),
  TTS p50 479 ms, upload accepted → audio ready p50 1.28 s. A handful of runs on one machine, not a
  benchmark.
- **Firefox**: the model and WebAssembly runtime load and the detector listens; Firefox's fake
  device (a tone) produced no turns.
- Not verified: real microphones and voices, background noise, Edge, mobile browsers, long sessions.

## Slice 2 results — 2026-12-04

**Implementation notes (refinements of the design above).**
- `ai_text` is the model's complete reply text; each `reply_chunks.text` is one trimmed sentence of
  it, so the chunks differ from `ai_text` only in whitespace between sentences.
- New endpoints: `GET /turns/{id}/stream` (events `turn`, `reply`, `chunk`, `done`, plus `timeout`
  when `STREAM_MAX_SECONDS` passes and `gone` if the turn disappears; both mean "poll instead") and
  `GET /turns/{id}/chunks/{seq}/audio`. `TurnEvents` gains `chunks`. All owner-checked.
- **Proxies must not compress the stream.** Next's built-in compression gzipped
  `text/event-stream` when the browser sent `Accept-Encoding`, which held every event until the
  stream ended (found in the browser test; curl without `Accept-Encoding` had not shown it). The
  API now sends `Cache-Control: no-cache, no-transform`, and the Caddyfile excludes the stream path
  from `encode`.
- On an LLM failure the sentence synthesizer is stopped *after* its current sentence rather than
  cancelled, so no audio object is left without a chunk row pointing to it.
- `NOTIFY` is also sent when a learner retry re-queues a failed job.
- Extra telemetry: `llm_first_sentence` (LLM stream start → first complete sentence).

**Measurements.** Same setup as slice 1 (production build, real local Whisper, Ollama
qwen2.5:7b-instruct, VOICEVOX; Chromium via Playwright at 1280×720; fake microphone looping the
same recording):
- Three hands-free exchanges with no input after the start click. **Upload → first sentence
  audible** (measured in the page with a performance mark): 0.91 s, 0.70 s, 0.60 s; a repeat run
  after a fallback fix: 0.94 s, 0.70 s, 0.61 s (slice 1, upload → whole reply audio starting:
  1.56 s, 1.04 s). The end-of-turn pause (1.2 s by default) comes on
  top. No upload started while the AI was speaking; no console errors.
- Server telemetry over the 34 turns on the test database (30 voice, 4 typed; including debugging
  runs): queue wait before transcription p50 10 ms (slice 1, polling: ~190 ms); LLM to first
  sentence p50 90 ms; upload accepted → first sentence audio stored p50 491 ms (max 1.19 s); → whole
  reply audio p50 746 ms; TTS per sentence p50 144 ms.
- Event stream timing through `next dev` (port 3000) and Tailscale Serve (8443) with
  `Accept-Encoding: gzip, br`: uncompressed, events arrive as they happen (first chunk 0.24–0.35 s
  after a typed turn was posted).
- A handful of runs on one machine with a warm model, not a benchmark.

**Not verified:** Caddy in Docker Compose (the `encode` exclusion is untested), real microphones,
Firefox and Edge playback of streamed sentences, mobile browsers, long sessions, many concurrent
streams (each open stream reads the database every 100 ms).

**Observed model behaviour (for slice 4):** qwen2.5:7b-instruct sometimes mixes English words into
replies (「recommending な料理」, 「よく hears ます」) and once emitted 「天妇罗」 (Chinese) and a
stray 「SocketAddress:」, in addition to the stray Chinese character seen in slice 1.
- If none of a reply's sentences can be loaded in the browser, the complete reply audio is
  autoplayed instead (found while testing: a broken fetch wrapper made the reply silent).

## Slice 3 design — barge-in (decided 2026-12-04)

FR-121 (P1): if the learner starts speaking while the AI speaks, the AI stops and the learner's
words become the next turn.

1. **Where it applies.** Hands-free mode only, while AI audio plays (streamed sentences or a whole
   reply's audio). While a turn is being transcribed or the model is thinking, the microphone
   stays released as in slice 1. Push-to-talk and typing are unchanged. A setting "Let me
   interrupt the AI" (on by default) turns it off, which restores slice 1/2 behaviour.
2. **Echo.** With barge-in the microphone stays open while the AI speaks, so its own voice can
   reach the microphone. Three layers, none of which removes the risk on every device:
   - the browser's echo cancellation (already requested from `getUserMedia`);
   - a stricter detector while the AI speaks (Silero speech threshold 0.3 → 0.6);
   - **duck, then confirm**: when speech *may* have started the AI's volume drops to 25 %; only
     when speech is confirmed (at least 0.4 s of speech frames) does playback stop. A false start
     restores the volume. Ducking also weakens any echo that triggered it.
   Headphones are recommended in the UI. Real echo cannot be tested with the headless browser's
   fake microphone; it must be tried on real hardware.
3. **What counts as heard.** The browser reports how many sentences had started playing
   (`heard_chunks`; null when a whole-reply audio file was playing, meaning "all of it"). The
   assistant turn keeps the text the model wrote (immutable, FR-012); the interruption is stored
   beside it (`ai_interrupted_at`, `ai_heard_chunks`, set once). The transcript shows the heard part
   normally and the rest as not heard. **The next prompt sees only the heard text**, followed by
   a short system note that the learner interrupted there, so the AI does not assume the learner
   heard the rest. (First implemented as a "…" at the end of the heard text; the model copied
   the ellipsis into its own replies, so it became a separate note. See results.) This refines "only what was played
   is kept as the AI turn": nothing is deleted, but only the heard part is conversation history.
4. **The reply job stops.** The worker checks for an interruption at every sentence boundary,
   stops reading the LLM stream and completes the reply with the sentences already produced; the
   sentences already queued for speech are still synthesized (at most a few) so the reply's audio
   still matches its text. An interrupted reply is never discarded: an LLM error after the
   interruption, or a crash and re-run, completes it from its stored sentences instead.
5. **API.** `POST /api/v1/turns/{reply_id}/interrupt` `{heard_chunks: int | null}` → `TurnEvents`;
   owner- and Origin-checked; only the reply of the latest learner turn; repeating it is a no-op
   (first interruption wins). It also completes the learner turn it answered, so the browser can
   upload the interrupting utterance at once (it waits for this response first). `Turn` gains
   `interruption: {heard_chunks, heard_text} | null`.
6. **Telemetry.** A `turn` event `barge_in` per interruption (latency: reply's first audio stored →
   interruption received). Browser-side, confirmed speech → playback stopped is measured in the
   end-to-end test.

## Slice 3 results — 2026-12-04

**Implementation notes.** `POST /turns/{id}/interrupt`, migration `0006_reply_interruption`
(`turns.ai_interrupted_at`, `turns.ai_heard_chunks`), `Turn.interruption`, conversation prompt
`conversation-3` (the interruption note). Browser: Silero's early speech start ducks the reply
(Web Audio gain or `<audio>` volume 25 %); its confirmed start (0.4 s of speech) stops playback,
posts the interruption with the number of sentences whose scheduled start time had passed, and
keeps the microphone open until the utterance ends; the upload waits for the interruption
response. "Let me interrupt the AI by speaking" is stored per browser
(`localStorage hanashi.barge-in`, on by default). An interrupted reply's later sentences are not
played and the finished reply is not autoplayed.

**Measurements.** Production build, Chromium via Playwright, real local Whisper, Ollama
qwen2.5:7b-instruct and VOICEVOX. The fake microphone loops the learner recording with no pause,
so the "learner" talks over every reply:
- Three replies, each interrupted after its first sentence started playing (barge-in mark about
  1.27 s after the first sentence became audible, which is when the looped speech came back).
  Each interruption was recorded before the interrupting utterance was uploaded (`interrupt` 200,
  then `turns/voice` 202); no `turn_in_progress` rejections, alerts or console errors. The
  transcript showed the heard first sentence and the faded rest.
- With "…" as the marker, the model began ending sentences with "…" (one reply even before any
  interruption, primed by the rule text). With the separate note, none of the next three replies
  did.
- The local model had already finished writing each reply when it was interrupted (≈1.3 s after
  its first audio), so the "stop generating" path ran only in the backend tests, with a model
  that pauses mid-reply.

**Not verified: echo.** Headless Chromium's fake microphone does not hear the speakers, so
whether the AI's own voice triggers barge-in with laptop speakers, desktop speakers or a phone is
untested; so are the stricter threshold and ducking against real echo. Try it with and without
headphones before relying on it; it can be switched off in the controls.

**Observed model behaviour (slice 4):** another garbage token in a reply (「gammakko さん」).

## Slice 4 — conversation polish (2026-12-05)

**Prompt `conversation-4`** (`backend/app/prompts/conversation.py`). Changes from `conversation-3`:
- "Talk like a real person in this scene, not an assistant or a teacher" (no praise of the
  learner's Japanese, offers of help or unasked explanations).
- One or two sentences usually, never more than three, with a **short first sentence**: the first
  sentence is synthesized and played first, so its length is part of the response time.
- A short あいづち/reaction first when it fits, in the scenario's register, varied.
- **Questions back "not every time"**, replacing "usually with a question": a question after every
  reply made the conversation feel like an interview.
- Leave the learner room to do what the scenario practises; repeat their words correctly if repeating
  them; read past obvious speech-recognition errors and ask naturally when unsure.
- The travel role is no longer "a *helpful* local person".

**Thinking cue.** While the learner waits (turn sent, transcribed or answered, AI not yet
speaking), three animated dots appear in the AI's place in the transcript (static with
`prefers-reduced-motion`; text equivalent "Thinking of a reply…", also in the status line). In
hands-free mode, if no reply audio has started **1.5 s** after the turn, a quiet two-note sound
plays once per wait (Web Audio oscillator, no audio file; never while a reply plays; the
microphone is released while waiting, so it cannot become a learner turn). The sound can be
switched off in the hands-free controls (stored in the browser). No spoken filler (「えーと」):
a filler chosen before the reply exists can contradict it.

**Evaluation.** `scripts/eval_conversation_models.py` now also reports "assistant-like" (a short
list of praise / offer-of-help / explanation phrases) and the median first-sentence length, next
to the existing "asks question", ">3 sentences" and Latin/non-JIS checks.

**Not verified:** the prompt change has **not** been run against the local model (the GPU was
reserved for other work), so no before/after numbers exist yet, and no `conversation-3` eval report
was saved to compare with. Run `scripts/eval_conversation_models.py` (the report records the prompt
version) and read the transcripts as well as the percentages. Not addressed:
English/Chinese/garbage tokens in replies (slices 1–3 observations); a prompt cannot reliably stop
them, and fixing them (a different model, a fine-tuned adapter, or a retry/filter on the spoken
text) is a model-selection question for M9.

## Amendment — keep the microphone device open between turns (2026-12-07)

**Problem.** With Bluetooth earbuds as the microphone (observed with Pixel Buds Pro 2 on Linux
and PipeWire), the start of each reply, or all of a short one, was not heard. Slice 1 released
the microphone while a turn was processed and reopened it afterwards (and, with barge-in, while
the AI spoke). Opening and closing a Bluetooth headset's microphone switches it between headset
(HFP) and music (A2DP) modes, and each switch drops a second or two of output. The streamed reply
starts about a second after the learner stops talking, inside that dropout. Server logs showed
every sentence synthesized; the loss was on the client. *Diagnosed from the code, the logs and the
device setup; not reproduced with the earbuds by me.*

**Decision.** While hands-free is on, the microphone *device* stays open between turns. While a
turn is processed or the AI speaks without barge-in, the detector is paused: no audio is
analysed, recorded or sent, as before. The device is released on **Mute** and when the
conversation is ended, so the learner still has an immediate way to close it.

**Consequences.** The browser's microphone indicator stays on for the whole hands-free
conversation, not only while listening; the on-screen state still says when speech is detected.
Bluetooth headsets stay in headset mode for the conversation (mono, lower-quality playback, but no
gaps). The "cannot become a learner turn" guarantee now rests on the paused detector instead of the
released device. Tests: `frontend/tests/vad-stream.test.ts` (wrapper keeps or releases the stream)
and `frontend/tests/handsfree.test.tsx` (device stays open while a reply plays; mute and end
release it).
