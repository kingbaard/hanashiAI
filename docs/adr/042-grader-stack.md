# ADR 042: A grader stack with the real models in Compose

**Status:** Accepted (requested 2026-12-15) · **Date:** 2026-12-15 · **Amends:** the AGENTS.md
rule "no GPU in the Compose stack", ADR 003 (model outside Compose). No public API change.

## Context

- **Grading needs the real system.** PA3 is graded by running it from the README: real tool calls
  over the network, real retrieval and agents coordinating. The mock stack (`make dev-up`) shows
  the coordination, but its replies are canned, and its dictionary and embeddings are fakes.
- **The real models were outside Compose.** Gemma 4 12B with LoRA adapters ran on the developer's
  GPU (ADR 003, 013), embeddings on a hand-converted GGUF (ADR 041), JMdict was imported by hand,
  and Whisper and VOICEVOX ran from local folders. A grader could not reproduce this.
- **The grader has a capable machine** and accepts large downloads (the developer's answer).

## Decision

**An opt-in grader stack:** `grader/compose.yaml`, on top of `compose.yaml`, started by
`grader/run.sh`. The main stack is unchanged: no GPU, models outside Compose.
- **`models` (one-off):** `grader/fetch_models.py` downloads the files and checks each against a
  pinned SHA-256:
  - Gemma 4 12B Q4_K_M and its draft model, the exact blobs behind `ollama pull gemma4:12b`, by
    digest from the public Ollama registry;
  - the three LoRA adapters, from the GitHub release `adapters-v1`.
  It skips verified files and resumes interrupted downloads.
- **`llm`:** `ghcr.io/ggml-org/llama.cpp:server-cuda-b13119` with the arguments of
  `tools/llama-server/serve.sh`. **It needs an NVIDIA GPU** (the developer chose GPU-only over a
  CPU default). b13119 is the first published image at or after the build that was evaluated
  (aa16847, in b13085).
- **`embeddings`:** text-embeddings-inference (CPU) serving `intfloat/multilingual-e5-small` from
  Hugging Face. Its vectors match the GGUF server's (cosine 1.0000 on test sentences), so the memory
  margin tuned in ADR 041 still applies.
- **`dictionary` (one-off):** downloads the current JMdict and runs `scripts/import_jmdict.py`
  (smoke test included) into the `dictionary` volume. It skips if the file exists.
- **Speech, optional (`run.sh --speech`, profile `speech`):** Whisper (`tools/whisper-server`, its
  own image, GPU) and VOICEVOX 0.26.2 (CPU). Without it, ASR and TTS are mocks and the grader types.
- **Settings:** the grader file sets every model setting for `api`, `worker` and `migrate`, the same
  values as the evaluated configuration. `.env` supplies only the database settings. Caddy is
  published on `127.0.0.1:${GRADER_PORT:-8080}` only.
- **`run.sh`** checks Docker, Compose v2, the NVIDIA runtime, GPU memory, disk and the port before
  starting, and stops or wipes the stack with `--down` / `--down --wipe`.

## Consequences

- **First start downloads about 9 GB** (more with speech) and takes 10–30 minutes; later starts
  about a minute.
- **Untested on a GPU in Docker.** The developer's Docker has no NVIDIA runtime. Tested instead:
  - the `b13119` CPU image with the same arguments: model, draft model and adapters load, and the
    model id is `gemma4-12b`;
  - the whole stack, with only `llm` swapped for the developer's GPU server (same model and
    adapters): a reply, a completed analysis citing JMdict, the order updated by the scene manager,
    and memory embedded by the embeddings container;
  - the fetcher's verify, resume and checksum-failure paths;
  - the dictionary job (219,524 entries; skips on a second run).
  - the Whisper image on CPU: it loads kotoba-whisper-v2.0 and transcribes a VOICEVOX clip of
    「こんにちは、元気ですか」 as 「こんにちは元気ですか」; the VOICEVOX 0.26.2 image starts and
    answers. Both healthchecks work.
- **JMdict is the current release**, not the developer's pinned 2026-12-06 one; analysis provenance
  records which.
- **Adapters are published** as GitHub release assets, under the Gemma terms of use. The download
  needs no login only if the repository is public; otherwise set `ADAPTERS_BASE_URL` in the
  `models` service to another host.
- **Adapter strengths:** the server starts with `--lora-init-without-apply`. It still reports a
  scale of 1.0, but the app states every adapter's strength on each request (the server is
  recognised by `LLAMA_SERVER_BASE_URL`), so the default does not matter to the app.
