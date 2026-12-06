# ADR 004 — Local ASR (Whisper) and TTS (VOICEVOX) for the MVP demo

**Status:** Accepted (M3) · **Date:** 2026-12-02 · **Extends:** [ADR 003](003-local-conversation-llm-for-mvp-demo.md) · **Amends:** PRD FR-011/FR-012 and §8 ("hosted" ASR/TTS), TDD §1 (Voice row)

## Context

The documents specify hosted Japanese ASR and TTS. As with the conversation model (ADR 003), the
demo author has a local GPU (RTX 5070 Ti, 16 GB) and wants no per-use costs. The M3 decision gate
requires benchmarking speech quality, latency and cost before choosing providers.

## Decision

1. **ASR: faster-whisper, served locally** by `tools/whisper-server` (a small FastAPI app in the
   repo, outside the backend image). It implements the OpenAI `POST /v1/audio/transcriptions`
   subset. The backend uses a generic `openai_compatible` ASR adapter, so Speaches, another
   compatible server or a hosted API (with `ASR_API_KEY`) can replace it by configuration alone.
   - Default model: **`kotoba-whisper-v2.0`** (`kotoba-tech/kotoba-whisper-v2.0-faster`, MIT; base model
     Apache-2.0). `large-v3-turbo` (MIT) stays enabled as an alternative.
   - Settings chosen for learner speech: **no initial prompt** (a prompt biases output toward its own
     style), `condition_on_previous_text=False`, VAD filtering against text invented over silence.
2. **TTS: VOICEVOX Engine 0.26.2, CPU build**, run on the host (`tools/voicevox/engine`, git-ignored).
   The backend adapter calls `/audio_query` and `/synthesis` and stores the returned WAV.
   - Default voice: **冥鳴ひまり ノーマル (style 14)**. Its terms (read from the engine's
     `/speaker_info` on 2026-12-02) allow commercial and non-commercial use **with the credit
     「VOICEVOX:冥鳴ひまり」**, which the UI shows beside every AI audio player. Other characters have
     different terms (e.g. No.7 is non-commercial only); changing `TTS_VOICE` requires checking them.
   - CPU, not the NVIDIA build: smaller download, leaves VRAM to the LLM and ASR, and synthesis of a
     one- to two-sentence reply took about 0.15 s (below).
3. As in ADR 003, these run on the **host**, not in Compose. No GPU, model weights or engine binaries
   go into the backend/frontend images. Both servers bind `127.0.0.1` by default.
4. The backend validates and stores the original upload, then **normalizes audio to 16 kHz mono
   PCM WAV** (PyAV) before ASR, so every ASR provider receives the same, simple format.

## Benchmark (decision gate) — synthetic, 2026-12-02

`tools/speech-bench/bench.py`; raw results in
[`docs/benchmarks/2026-12-02-asr-tts-synthetic.json`](../benchmarks/2026-12-02-asr-tts-synthetic.json).
20 sentences × 2 VOICEVOX voices (冥鳴ひまり, 青山龍星) = 40 clips, including 8 sentences with
deliberate learner mistakes (e.g. 友達**に**映画を見ました, 勉強する**です**, 寒い**でした**), plus 3 s of
silence and 3 s of low noise. Whisper on the RTX 5070 Ti (float16); times are per HTTP request on
localhost, warm model.

| ASR model | Mean CER, correct sentences | Mean CER, error sentences | Exact matches | Learner errors kept | Text over silence/noise | p50 / p95 latency |
|---|---|---|---|---|---|---|
| kotoba-whisper-v2.0 | 0.000 | 0.022 | 37/40 | **15/16** | none | 0.111 / 0.115 s |
| large-v3-turbo | 0.004 | 0.046 | 34/40 | 14/16 | none | 0.117 / 0.121 s |

VOICEVOX synthesis (CPU, 冥鳴ひまり/青山龍星): p50 0.145 s, p95 0.178 s per sentence.

Observations:
- Both models "corrected" おいしい**く**ない → おいし**く**ない once (male voice): the learner's
  mistake disappeared. This is exactly why the editable transcript (M4) and the rule that ASR text is
  a hypothesis matter.
- large-v3-turbo also misheard お会計 → お会見 and 高いの人 → 高いの忍.
- CER counts kana/kanji spelling differences (おいしい vs 美味しい) as errors; "errors kept" checks only
  the mistaken part.

**Limits:** synthetic, clean, native-sounding speech. It says nothing about learner accents,
hesitations, room noise or laptop microphones, so real accuracy will be lower. Re-run with real
recordings (`--recordings DIR`, see the script) before drawing quality conclusions. Latency excludes
upload, queueing, the LLM and browser playback; end-to-end timings are recorded by the app (FR-116).

## End-to-end check in real browsers — 2026-12-02

Headless Chromium and Firefox (Playwright), 1280×720, app running outside Docker (uvicorn, worker,
Next dev server) against the real local Ollama, Whisper server and VOICEVOX. Chromium's fake
microphone played a VOICEVOX recording of 「すみません、昨日、友達に映画を見ました。おすすめの料理は何ですか。」.

- Chromium recorded `audio/webm;codecs=opus`. Transcript: 「すみません、昨日、友達**に**映画を見ました
  おすすめの料理は何ですか?」; the particle mistake was kept. A reply was generated and spoken.
  Both recordings were fetched and decoded by the browser, with no console errors.
- Stop → reply text visible / → reply audio ready, as seen by the browser (includes upload and
  500 ms polling): 2.78 s / 3.57 s on the first (cold) run and 0.79 s / 1.57 s on the next.
  Server telemetry over the 3 replied turns of the session: upload accepted → audio ready p50 1.17 s,
  max 2.89 s; ASR p50 134 ms; LLM p50 204 ms (max 1.9 s, cold); TTS p50 465 ms. These are a handful
  of runs on one machine, not a latency benchmark.
- Firefox 159 also recorded WebM/Opus. Its fake microphone produces a tone, which was correctly
  reported as "No speech was recognized". With the microphone blocked, the denied-permission message
  appeared and the Record button stayed usable.
- Not verified: Edge, real microphones and voices, Docker networking.

## Consequences

- No per-use cost for ASR/TTS (`cost_estimate_usd` stays null). Audio never leaves the host, so the
  FR-101 notice says recordings are processed by this server's speech services.
- The demo needs three host processes besides the app: Ollama, the Whisper server and VOICEVOX.
  If one is down, turns fail with a typed `unavailable` error at that stage, and the UI offers a
  retry that reuses the stored recording.
- VRAM with qwen2.5:7b, kotoba-whisper and large-v3-turbo loaded: about 9.6 of 16 GB.
- `faster-whisper` 1.2.1 needs PyAV < 16 (newer PyAV removed an argument it uses); pinned in
  `tools/whisper-server/pyproject.toml`.

## Reverting

Point `ASR_BASE_URL` at a hosted OpenAI-compatible transcription API with `ASR_API_KEY`, or add a
vendor adapter behind `SpeechRecognizer`/`SpeechSynthesizer`, and re-run the benchmark.
