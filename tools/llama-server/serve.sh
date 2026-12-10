#!/usr/bin/env bash
# Gemma 4 12B with LoRA adapters on llama-server, for every LLM role (ADR 013). `make llama-server`.
#
# Uses the weights and draft model that `ollama pull gemma4:12b` already downloaded, and Ollama's
# sampling defaults, so replies match what was evaluated on Ollama. Ollama must not hold the model
# at the same time: two copies do not fit on a 16 GB GPU.
#
#   LLAMA_SERVER_BIN   llama-server binary (tested: llama.cpp aa16847, built with CUDA)
#   LLAMA_ADAPTERS     space-separated adapter files; each is known to the app by its file name
#                      without .gguf (CONVERSATION_LEVEL_ADAPTERS). "none" = no adapter.
#   LLAMA_SERVER_HOST / LLAMA_SERVER_PORT   default 127.0.0.1 / 8095
#   GEMMA_GGUF, GEMMA_DRAFT_GGUF            use other files than Ollama's
set -euo pipefail

BIN=${LLAMA_SERVER_BIN:-$HOME/llama.cpp/build-cuda/bin/llama-server}
ADAPTERS=${LLAMA_ADAPTERS:-$HOME/models/gemma4-12b/level-beginner-v3.gguf $HOME/models/gemma4-12b/style-kansai-v1.gguf $HOME/models/gemma4-12b/style-tsugaru-v1.gguf}
HOST=${LLAMA_SERVER_HOST:-127.0.0.1}
PORT=${LLAMA_SERVER_PORT:-8095}
LOCAL=http://127.0.0.1:$PORT

modelfile=$(ollama show gemma4:12b --modelfile 2>/dev/null || true)
MODEL=${GEMMA_GGUF:-$(awk '$1 == "FROM" { print $2; exit }' <<<"$modelfile")}
DRAFT=${GEMMA_DRAFT_GGUF:-$(awk '$1 == "DRAFT" { print $2; exit }' <<<"$modelfile")}

die() { echo "llama-server: $*" >&2; exit 1; }
[ -x "$BIN" ] || die "no binary at $BIN (set LLAMA_SERVER_BIN)"
[ -r "$MODEL" ] || die "model file not found: '$MODEL' (ollama pull gemma4:12b, or set GEMMA_GGUF)"
[ -r "$DRAFT" ] || die "draft model not found: '$DRAFT' (without it analysis takes twice as long; set GEMMA_DRAFT_GGUF)"
if curl -sf "$LOCAL/health" >/dev/null; then die "something already answers on port $PORT"; fi

lora=()
if [ "$ADAPTERS" != none ]; then
  for file in $ADAPTERS; do
    [ -r "$file" ] || die "adapter not found: $file"
    lora+=(--lora "$file")
  done
fi

if [ -n "$(ollama ps 2>/dev/null | tail -n +2)" ]; then
  echo "llama-server: unloading Ollama's copies from the GPU"
  ollama ps | tail -n +2 | awk '{ print $1 }' | xargs -r -n1 ollama stop
  sleep 3
fi

"$BIN" -m "$MODEL" -a gemma4-12b -ngl 99 -c 8192 -np 1 \
  --spec-type draft-mtp --spec-draft-n-max 3 --spec-draft-backend-sampling --spec-draft-model "$DRAFT" \
  --top-k 64 --top-p 0.95 --min-p 0 --repeat-penalty 1.1 --repeat-last-n 64 \
  --host "$HOST" --port "$PORT" "${lora[@]}" &
server=$!
trap 'kill "$server" 2>/dev/null || true; wait "$server" 2>/dev/null || true' EXIT
trap 'exit 0' INT TERM

until curl -sf "$LOCAL/health" >/dev/null; do
  kill -0 "$server" 2>/dev/null || die "the server stopped while loading"
  sleep 1
done

# Adapters start at full strength, also for requests that do not mention them. The app states
# every strength itself; this makes "off" the default for anything else that calls the server.
if [ ${#lora[@]} -gt 0 ]; then
  off=$(curl -sf "$LOCAL/lora-adapters" | python3 -c \
    'import json, sys; print(json.dumps([{"id": a["id"], "scale": 0} for a in json.load(sys.stdin)]))')
  curl -sf -X POST "$LOCAL/lora-adapters" -H 'Content-Type: application/json' -d "$off" >/dev/null
fi
echo "llama-server: ready on http://$HOST:$PORT/v1 (model gemma4-12b; adapters, off by default: $ADAPTERS)"
wait "$server"
