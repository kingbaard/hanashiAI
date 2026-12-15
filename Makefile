# Developer entrypoints. Each target is what CI runs (see .github/workflows/ci.yml).
.PHONY: grade grade-speech grade-down help setup check backend-check frontend-check format dev-up dev-down dev-logs openapi api-types whisper voicevox speech-bench analysis-model local-model llama-server

COMPOSE_DEV = docker compose -f compose.yaml -f compose.dev.yaml

help:
	@grep -E '^[a-z-]+:' Makefile | cut -d: -f1

setup:            ## install pinned dependencies
	cd backend && uv sync --locked
	cd frontend && npm ci

check: backend-check frontend-check

backend-check:    ## format check, lint, strict types, tests (embedded Postgres if TEST_DATABASE_URL unset)
	cd backend && uv run ruff format --check . && uv run ruff check . && uv run mypy app tests scripts && uv run pytest

frontend-check:   ## format check, lint, types, unit tests, production build, bundle secret scan
	cd frontend && npm run format:check && npm run lint && npm run typecheck && npm test && npm run build && npm run check:bundle

format:
	cd backend && uv run ruff format . && uv run ruff check --fix .
	cd frontend && npm run format

openapi:          ## print runtime OpenAPI (compare with docs/API_SPECIFICATION.yaml)
	cd backend && uv run python scripts/dump_openapi.py

api-types:        ## regenerate frontend types from docs/API_SPECIFICATION.yaml
	cd frontend && npm run gen:api

whisper:          ## local Whisper transcription server on 127.0.0.1:8090 (ADR 004; GPU if available)
	cd tools/whisper-server && WHISPER_MODELS=$${WHISPER_MODELS:-kotoba-whisper-v2.0,large-v3-turbo} uv run python server.py

voicevox:         ## local VOICEVOX Engine on 127.0.0.1:50021 (download: docs/DEPLOYMENT.md)
	tools/voicevox/engine/run --host $${VOICEVOX_HOST:-127.0.0.1} --port 50021

sbv2:             ## experimental Style-Bert-VITS2 voices on 127.0.0.1:8096 (ADR 031; set SBV2_BASE_URL)
	cd tools/style-bert-vits2 && uv run python server.py

local-model:      ## create gemma4-12b-ctx8k, the local model for every LLM role (ADR 010; needs gemma4:12b pulled)
	ollama create gemma4-12b-ctx8k -f tools/ollama/gemma4.Modelfile

llama-server:     ## Gemma 4 with the beginner adapter on 127.0.0.1:8095 (ADR 013; needs gemma4:12b pulled)
	tools/llama-server/serve.sh

analysis-model:   ## previous analysis model qwen3.5-9b-ctx8k (M9; needs qwen3.5:9b pulled)
	ollama create qwen3.5-9b-ctx8k -f tools/ollama/analysis.Modelfile

speech-bench:     ## ASR/TTS benchmark against the local servers (ADR 004)
	uv run --no-project --with httpx python tools/speech-bench/bench.py

grade:            ## the full stack with its real models, for grading (ADR 042; NVIDIA GPU)
	grader/run.sh

grade-speech:     ## the same, with Whisper and VOICEVOX
	grader/run.sh --speech

grade-down:       ## stop the grader stack
	grader/run.sh --down

dev-up:           ## start the full stack with mock providers on http://localhost:8080
	test -f .env || cp .env.example .env
	$(COMPOSE_DEV) up --build -d --wait --wait-timeout 300 api worker frontend caddy
	$(COMPOSE_DEV) ps

dev-down:
	$(COMPOSE_DEV) down

dev-logs:
	$(COMPOSE_DEV) logs -f --tail=100
