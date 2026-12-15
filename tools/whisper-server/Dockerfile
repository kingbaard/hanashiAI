# syntax=docker/dockerfile:1
# Whisper transcription server (ADR 004) for the grader stack's speech option (ADR 042).
# CUDA comes from the pip packages in uv.lock; the GPU itself from the NVIDIA Container Toolkit.
FROM ghcr.io/astral-sh/uv:0.12.13 AS uv

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY server.py ./
EXPOSE 8090
CMD ["python", "server.py"]
