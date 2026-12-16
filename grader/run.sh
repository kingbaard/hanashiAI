#!/usr/bin/env bash
# Start hanashiAI with its real models for grading (ADR 042).
#
#   grader/run.sh            Gemma 4 12B, JMdict, embedding memory; type your replies
#   grader/run.sh --speech   also Whisper (speech recognition) and VOICEVOX (voices)
#   grader/run.sh --down     stop it (add --wipe to also delete its data and downloads)
#   grader/run.sh --logs     follow the logs
#
# Needs: Docker with Compose v2, an NVIDIA GPU with about 12 GB of memory (16 GB with --speech),
# the NVIDIA Container Toolkit, and about 20 GB of disk. The first start downloads about 9 GB
# (more with --speech) and can take 10-30 minutes; later starts take about a minute.
# Then open http://localhost:${GRADER_PORT:-8080}.
set -euo pipefail
cd "$(dirname "$0")/.."

PORT=${GRADER_PORT:-8080}
compose=(docker compose -p hanashi-grader -f compose.yaml -f grader/compose.yaml)
speech=0
case "${1:-}" in
  --speech) speech=1 ;;
  --down)
    if [ "${2:-}" = "--wipe" ]; then "${compose[@]}" --profile speech down -v; else "${compose[@]}" --profile speech down; fi
    exit 0 ;;
  --logs) exec "${compose[@]}" --profile speech logs -f ;;
  "") ;;
  *) sed -n '2,13p' "$0"; exit 2 ;;
esac

die() { echo "grader: $*" >&2; exit 1; }
say() { echo "grader: $*"; }

# --- checks ---------------------------------------------------------------------------------
command -v docker >/dev/null || die "Docker is not installed"
docker compose version >/dev/null 2>&1 || die "Docker Compose v2 is needed ('docker compose')"
docker info >/dev/null 2>&1 || die "cannot talk to the Docker daemon (is it running? are you in the docker group?)"
# The nvidia runtime, or an NVIDIA device found through CDI. (Docker lists its CDI folders even
# when they are empty, so those alone say nothing.)
if ! docker info --format '{{json .Runtimes}}' | grep -q nvidia \
  && ! docker info --format '{{json .DiscoveredDevices}}' 2>/dev/null | grep -q 'nvidia.com/gpu'; then
  die "Docker cannot use an NVIDIA GPU: install the NVIDIA Container Toolkit
  (https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html),
  then run: sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker"
fi
if command -v nvidia-smi >/dev/null; then
  mem=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | sort -n | tail -1)
  need=$(( speech ? 15000 : 11500 ))
  [ "${mem:-0}" -ge "$need" ] || say "warning: the largest GPU has ${mem} MiB; about ${need} MiB is needed"
fi
free_gb=$(df -Pk . | awk 'NR==2 { print int($4 / 1048576) }')
[ "$free_gb" -ge 20 ] || say "warning: ${free_gb} GB free on this disk; about 20 GB is needed"
if (exec 3<>/dev/tcp/127.0.0.1/"$PORT") 2>/dev/null; then
  die "port $PORT is in use; set GRADER_PORT to another port"
fi

# --- configuration --------------------------------------------------------------------------
# The grader compose file sets every model setting; .env only supplies the database password.
[ -f .env ] || cp .env.example .env
if [ "$speech" = 1 ]; then
  export GRADER_ASR_PROVIDER=openai_compatible GRADER_TTS_PROVIDER=voicevox
  compose+=(--profile speech)
fi
export GRADER_PORT=$PORT

# --- start ----------------------------------------------------------------------------------
say "building and starting (the first run downloads the models; follow it with: grader/run.sh --logs)"
services=(api worker frontend caddy llm embeddings)
[ "$speech" = 1 ] && services+=(whisper voicevox)
"${compose[@]}" up -d --build --wait --wait-timeout 3600 "${services[@]}" \
  || die "something did not start; see: ${compose[*]} logs --tail 50"
say "ready: http://localhost:$PORT  (speech: $([ "$speech" = 1 ] && echo on || echo 'off, type your replies'))"
say "stop with: grader/run.sh --down"
