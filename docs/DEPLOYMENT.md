# hanashiAI — Local development and deployment (M3)

## Services

| Service | Image | Networks | Published ports | Notes |
|---|---|---|---|---|
| `postgres` | `postgres:16.13-alpine` | `db` (internal) | none (dev: `127.0.0.1:5432`) | Volume `pgdata` |
| `migrate` | backend | `db`, `app` | none | One-shot `alembic upgrade head`; `api`/`worker` wait for it |
| `api` | backend | `db`, `app` | none | FastAPI on `:8000`; health checked via `/health/ready` |
| `worker` | backend | `db`, `app` | none | Durable job loops: `voice` lane (conversation replies) and `analysis` lane, separate concurrency; heartbeat health check |
| `frontend` | frontend | `app` | none | Next.js standalone on `:3000` |
| `caddy` | `caddy:2.10-alpine` | `app` | `80`, `443` (dev: `127.0.0.1:8080`) | Routes `/api/*` → api, everything else → frontend |

The `db` network is `internal: true`: PostgreSQL has no route to or from the internet and
no published port in the base file. `/health/*` is not routed by Caddy; it is used by
Docker health checks inside the Compose network.

Volumes: `pgdata` (database), `audio` (private learner/AI audio, mounted at `/data/audio`),
`dictionary` (read-only at `/data/dictionary`; holds the pinned JMdict SQLite, see "Dictionary" below),
`caddy_data`/`caddy_config` (certificates and Caddy state).

## Local development (mock providers)

Requirements: Docker with Compose v2.24+ (for `!override`).

```sh
cp .env.example .env
docker compose -f compose.yaml -f compose.dev.yaml up --build -d --wait api worker frontend caddy
docker compose -f compose.yaml -f compose.dev.yaml ps     # all services healthy; migrate exited 0
open http://localhost:8080                                 # frontend
docker compose -f compose.yaml -f compose.dev.yaml exec api \
  python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/health/ready').read().decode())"
```

`make dev-up` / `make dev-down` wrap the same commands. With the dev override, analysis and
the dictionary use the deterministic **fake** adapters. Conversation, ASR and TTS come from
`.env`: by default three **local servers on the host** (ADR 003, ADR 004). For a run without
any models set `CONVERSATION_PROVIDER=fake`, `ASR_PROVIDER=fake` and `TTS_PROVIDER=fake`.

| Role | Local server | Start | Default URL (backend on host) |
|---|---|---|---|
| Conversation, scene manager, analysis (ADR 010) | Ollama, `gemma4-12b-ctx8k` | `ollama serve` (system service) | `http://127.0.0.1:11434/v1` |
| ASR | `tools/whisper-server` (faster-whisper, GPU) | `make whisper` | `http://127.0.0.1:8090/v1` |
| TTS | VOICEVOX Engine 0.26.2 (CPU) | `make voicevox` | `http://127.0.0.1:50021` |

### Local speech servers (ADR 004)

```sh
# Whisper: first start downloads kotoba-whisper-v2.0 (~1.5 GB) and large-v3-turbo (~1.6 GB) from Hugging Face.
make whisper                              # needs uv; CUDA libraries come from pip wheels
curl -s http://127.0.0.1:8090/health      # {"status":"ok","device":"cuda",...}

# VOICEVOX: one-time download (~1.9 GB) of the Linux CPU build into tools/voicevox/engine (git-ignored).
mkdir -p tools/voicevox && cd tools/voicevox
wget -O engine.7z https://github.com/VOICEVOX/voicevox_engine/releases/download/0.26.2/voicevox_engine-linux-cpu-x64-0.26.2.7z.001
uvx --from py7zr python -c "import py7zr; py7zr.SevenZipFile('engine.7z').extractall('.')"
mv linux-cpu-x64 engine && rm engine.7z && cd ../..
make voicevox
curl -s http://127.0.0.1:50021/version    # "0.26.2"
```

- Each session has its own voice, from the list in `backend/app/providers/voicevox.py` (ADR 019);
  `TTS_VOICE` is the fallback.
- `TTS_VOICE=14` is 冥鳴ひまり (ノーマル). Its terms require the credit 「VOICEVOX:冥鳴ひまり」, which the UI
  shows next to every AI audio player. Other characters have other terms (`/speaker_info` on the
  engine); check them before changing the voice.
- **Experimental, Style-Bert-VITS2 (ADR 031).** A more natural Japanese voice, offered beside VOICEVOX's.
  One-time setup, about 2.1 GB of models (CC BY-SA 4.0) into `tools/style-bert-vits2/models` (git-ignored):
  ```sh
  cd tools/style-bert-vits2 && uv sync && uv run python -c "from huggingface_hub import snapshot_download as d; \
    d('ku-nlp/deberta-v2-large-japanese-char-wwm', local_dir='models/bert/deberta-v2-large-japanese-char-wwm', \
      allow_patterns=['config.json','model.safetensors','special_tokens_map.json','tokenizer_config.json','vocab.txt']); \
    d('litagin/style_bert_vits2_jvnv', local_dir='models/voices', allow_patterns=['jvnv-F1-jp/*','jvnv-F2-jp/*','jvnv-M1-jp/*'])" && cd ../..
  make sbv2                                  # GPU, about 1.7 GB of video memory
  curl -s http://127.0.0.1:8096/voices       # jvnv-F1-jp, jvnv-F2-jp, jvnv-M1-jp
  ```
  Then set `SBV2_BASE_URL=http://127.0.0.1:8096`. Its voices have IDs starting `sbv2-`; the UI shows the
  credit 「Style-Bert-VITS2 / JVNV corpus (CC BY-SA 4.0)」.
- Containers reach these servers via `host.docker.internal`, which needs them to listen beyond
  `127.0.0.1`: `WHISPER_HOST=0.0.0.0 make whisper`, `VOICEVOX_HOST=0.0.0.0 make voicevox` (and
  Ollama as below). Firewall ports 8090, 50021 and 11434 from other machines. *(Not verified here:
  the Docker daemon was not accessible.)*
- Benchmark: `make speech-bench` (synthetic) or with your own recordings, see
  `tools/speech-bench/bench.py` and ADR 004.

### Local model (Ollama, ADR 003 and ADR 010)

```sh
ollama pull gemma4:12b                   # 7.7 GB; about 9 GB of VRAM when loaded
make local-model                         # gemma4-12b-ctx8k: the same weights with an 8k context
curl -s http://127.0.0.1:11434/v1/models # must list the model
```

Gemma 4 thinks by default: set `CONVERSATION_REASONING_EFFORT=none`, `ANALYSIS_REASONING_EFFORT=none`
and `SCENE_MANAGER_REASONING_EFFORT=none`. The same model and URL serve every LLM role.

- **Backend on the host** (no Docker): `CONVERSATION_BASE_URL=http://127.0.0.1:11434/v1`.
- **Backend in Docker:** `CONVERSATION_BASE_URL=http://host.docker.internal:11434/v1`. Compose maps
  `host.docker.internal` to the host gateway for `api`/`worker`, but Ollama listens on
  `127.0.0.1` by default, which containers cannot reach. Make it listen on the Docker bridge,
  e.g. `sudo systemctl edit ollama` → `[Service]` `Environment="OLLAMA_HOST=0.0.0.0:11434"`,
  then restart it, and firewall port 11434 from other machines. *(Not verified in this
  environment: the Docker daemon was not accessible.)*
- Any other OpenAI-compatible server works the same way (llama.cpp `llama-server`, vLLM, LM Studio);
  set `CONVERSATION_API_KEY` if it requires one.
- If the server is down, turns fail with `unavailable` after `JOB_MAX_ATTEMPTS` tries and the UI
  shows the error; the learner can send another reply.
- Opt-in live check: `cd backend && LIVE_LLM_BASE_URL=http://127.0.0.1:11434/v1 uv run pytest tests/test_live_llm.py -m live_llm -s`.

### Local model with the beginner adapter (llama-server, ADR 013)

Replaces Ollama for every LLM role. Needs `gemma4:12b` pulled with Ollama (its weights and draft
model are used), a CUDA build of llama.cpp (tested: `aa16847`) and the adapter file.

```sh
make llama-server       # 127.0.0.1:8095; paths and port: see tools/llama-server/serve.sh
```

```sh
LLAMA_SERVER_BASE_URL=http://127.0.0.1:8095/v1        # each request then states its adapters
CONVERSATION_LEVEL_ADAPTERS='{"beginner":"level-beginner-v3"}'
CONVERSATION_BASE_URL=http://127.0.0.1:8095/v1        # the same for ANALYSIS_ and SCENE_MANAGER_
CONVERSATION_MODEL=gemma4-12b                         # the same for ANALYSIS_ and SCENE_MANAGER_
```

- Start it before the worker and leave Ollama idle: two copies of the model do not fit in 16 GB.
- Replies fail with `configuration_error` if a configured adapter is not loaded.
- Back to Ollama: restore the URLs and models, and unset the first two variables.

Without Docker (three terminals, Postgres reachable via `DATABASE_URL`):

```sh
cd backend && uv run alembic upgrade head && uv run uvicorn app.asgi:app --port 8000
cd backend && uv run python -m app.worker                          # transcribes, replies, speaks
cd frontend && API_PROXY_TARGET=http://127.0.0.1:8000 npm run dev   # http://localhost:3000
```

Mutating API calls need an allowed `Origin` header (browsers send it automatically). From
curl: `curl -X POST -H 'Origin: http://localhost:8080' -H 'Content-Type: application/json'
-d '{"scenario":"travel"}' http://localhost:8080/api/v1/sessions`.

For backend tests only: `cd backend && uv sync && uv run pytest` (tests start an
embedded PostgreSQL via the `pgserver` dev dependency unless `TEST_DATABASE_URL` is set).

### Grader stack: everything in Docker (ADR 042)

`grader/run.sh` (or `make grade`) runs the whole app with its real models in Compose: Gemma 4 12B
with the LoRA adapters on an NVIDIA GPU, text-embeddings-inference for memory, a JMdict import job,
and, with `--speech`, Whisper and VOICEVOX. It needs the NVIDIA Container Toolkit. The sections
below describe the same services run by hand on the host.

### Embedding server (partner memory, ADR 041)

Memory is off unless `EMBEDDING_PROVIDER` is set. Locally it runs on the CPU (no VRAM) with
`intfloat/multilingual-e5-small` (MIT licence, 118M parameters, 384 dimensions) converted to GGUF:

```sh
# once: download (~470 MB) and convert; the model is a BERT with an XLM-R tokenizer, which
# llama.cpp's converter only accepts through its XLM-R path, so the config is adjusted and all
# 512 position embeddings are kept (see tools/convert_e5.py)
python tools/convert_e5.py ~/models/multilingual-e5-small ~/models/multilingual-e5-small-f16.gguf
llama-server -m ~/models/multilingual-e5-small-f16.gguf -a multilingual-e5-small \
  --embeddings --pooling mean -ngl 0 -c 2048 -b 2048 -ub 2048 -np 4 --host 127.0.0.1 --port 8097
```

If importing `sentencepiece_model_pb2` fails with ``cannot import name 'runtime_version'``, the
protobuf in that environment is too old: install a newer one into a separate folder
(`uv pip install --target /tmp/pb protobuf`) and run with `PYTHONPATH=/tmp/pb`.

Then `EMBEDDING_PROVIDER=openai_compatible` and `EMBEDDING_BASE_URL=http://127.0.0.1:8097/v1`. Any
`/v1/embeddings` service works (a hosted one too); after changing model, re-run
`backend/scripts/eval_memory.py` and set `MEMORY_MIN_MARGIN` from it, and expect old memories made
with the other model to be ignored (their vectors have another size, or another meaning).

## Production requirements

The API and worker **refuse to start** with `APP_ENV=production` unless all of the following
hold (enforced in `backend/app/core/settings.py`):

- `ALLOWED_ORIGINS` lists only `https://` origins (your public URL, e.g. `https://app.example.com`).
- No role uses the `fake` provider. Each role has its `*_API_KEY` set unless its provider is
  keyless (`openai_compatible` or `voicevox`, i.e. local servers; ADR 003, ADR 004). The analysis
  role still has only a fake adapter, so a production deployment is **not possible yet** (M6).
- `DICTIONARY_PROVIDER=jmdict` (not `fake`), with the dictionary file in the `dictionary` volume and `JMDICT_VERSION` and `JMDICT_CONTENT_SHA256` pinned.

Additionally (operator responsibilities, not automatically verified):

0. **No authentication (ADR 002).** Anyone who can reach the URL can use the app, read every
   session and spend the provider budget. Run the demo on localhost or a private network. If it
   must be internet-reachable, add a shared password gate in the `Caddyfile` site block:

   ```caddy
   basic_auth {
       # generate the hash with: docker compose run --rm caddy caddy hash-password
       demo <bcrypt-hash>
   }
   ```

   This is a single shared gate, not per-user isolation. Keep `MAX_SESSION_SPEND_USD` low.

1. **TLS:** set `SITE_ADDRESS` to the public hostname (e.g. `app.example.com`), point DNS at
   the host, expose ports 80 and 443 (`HTTP_PORT=80`, `HTTPS_PORT=443`). Caddy obtains and
   renews certificates automatically and persists them in `caddy_data`. Do not use the dev
   override in production.
2. **Secrets (provider API keys, Postgres password):** keep `.env` out of version control, readable only by the deploy user
   (`chmod 600 .env`), or use Docker secrets / your host's secret store. Secrets are read at
   runtime from the environment and are never baked into images. The frontend image contains
   no server environment; the build fails if `check-bundle-secrets` detects key material.
3. **Postgres password:** use a long, URL-safe random value (it is embedded in `DATABASE_URL`).
4. **Firewall:** allow only 80/443 (and SSH) inbound.
5. **Backups:** schedule `pg_dump` of `pgdata` and a copy of the `audio` volume under the
   published retention policy; restore testing is an M9 exit test.
6. **Migrations:** forward-only in production; the `migrate` service runs on every `up`.
7. **Live turn events (ADR 005):** `GET /api/v1/turns/{id}/stream` is a Server-Sent Events
   stream. Any proxy in front of the app must pass it through unbuffered and uncompressed: the API
   sends `Cache-Control: no-cache, no-transform` and `X-Accel-Buffering: no`, and the `Caddyfile`
   excludes the path from `encode`. If you add another proxy (nginx, a CDN), disable buffering
   and compression for that path. Otherwise every event is held back until the reply is
   complete, so nothing plays early. Each open stream reads the database every
   `STREAM_POLL_MS` (100 ms).

## Health checks

| Endpoint | Meaning |
|---|---|
| `GET /health/live` | Process is up; no dependency checks |
| `GET /health/ready` | DB reachable, schema at Alembic head, audio dir writable, dictionary provider loaded; `503` otherwise (does not probe the model servers) |
| `python -m app.worker --check-heartbeat` | Worker wrote a heartbeat within `3 × max(WORKER_POLL_INTERVAL_SECONDS, 1 s) + 5 s` (only written while the DB is reachable) |

## Dictionary (JMdict, M5)

The dictionary is a read-only SQLite file built offline from EDRDG's JMdict (ADR 006). Build it
on any machine with the backend environment, then put it into the `dictionary` volume:

```bash
curl -L -o JMdict_e.gz http://ftp.edrdg.org/pub/Nihongo/JMdict_e.gz
cd backend && uv run python scripts/import_jmdict.py ../JMdict_e.gz ../.data/dictionary/jmdict.sqlite
# copy into the named volume (read-only for api/worker)
docker run --rm -v hanashi_dictionary:/data/dictionary -v "$PWD/../.data/dictionary:/src:ro" \
  alpine cp /src/jmdict.sqlite /data/dictionary/jmdict.sqlite
```

The importer prints the release date, the source file's SHA-256 and the built content's
SHA-256: set `DICTIONARY_PROVIDER=jmdict`, `JMDICT_VERSION=<release date>` and
`JMDICT_CONTENT_SHA256=<content hash>` in `.env`, and record the checksums with the deployment.
The API and worker recompute the content hash at startup (about 2 s) and refuse to start on a
file that was changed after import or does not match the pin ([ADR 051](adr/051-dictionary-content-hash.md)).
To update: import the new release (the previous file stays in place until the new one passes its
smoke test), copy it in, change `JMDICT_VERSION` and `JMDICT_CONTENT_SHA256`, restart `api` and
`worker`. Roll back by copying
the previous file back. `/sources` shows the active release, licence and checksum.

