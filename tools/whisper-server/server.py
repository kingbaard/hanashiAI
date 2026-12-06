"""Local OpenAI-compatible transcription server for the hanashiAI MVP demo (ADR 004).

    uv run python server.py            # http://127.0.0.1:8090/v1

Implements the subset of ``POST /v1/audio/transcriptions`` the backend's
``openai_compatible`` ASR adapter uses, so the backend can switch between this server,
another compatible server (e.g. Speaches) or a hosted API by configuration alone.

Learner-speech choices (the product must not hide learner mistakes):
- no initial prompt by default: a prompt biases Whisper toward the prompt's style;
- ``condition_on_previous_text=False``: avoids repetition loops/hallucination carry-over;
- VAD filtering: reduces text invented over silence (a known Whisper failure in Japanese,
  e.g. 「ご視聴ありがとうございました」).

Environment:
  WHISPER_HOST (127.0.0.1)  WHISPER_PORT (8090)
  WHISPER_MODELS            comma-separated allowlist; the first is the default and is preloaded
                            (default: kotoba-whisper-v2.0,large-v3-turbo)
  WHISPER_DEVICE            cuda | cpu | auto (default auto)
  WHISPER_COMPUTE_TYPE      default float16 on CUDA, int8 on CPU
  WHISPER_BEAM_SIZE         default 5
"""

from __future__ import annotations

import asyncio
import ctypes
import glob
import logging
import os
import site
import tempfile
import threading
import time
import uuid
from typing import Annotated, Any


def _preload_cuda_libraries() -> None:
    """Load pip-installed CUDA 12 libraries (nvidia-cublas-cu12, nvidia-cudnn-cu12) globally
    so CTranslate2 finds them without a system CUDA toolkit or LD_LIBRARY_PATH."""
    patterns = ["nvidia/cublas/lib/libcublasLt.so.*", "nvidia/cublas/lib/libcublas.so.*", "nvidia/cudnn/lib/libcudnn*.so.*"]
    for base in site.getsitepackages():
        for pattern in patterns:
            for path in sorted(glob.glob(os.path.join(base, pattern))):
                try:
                    ctypes.CDLL(path, mode=ctypes.RTLD_GLOBAL)
                except OSError:
                    pass


_preload_cuda_libraries()

import ctranslate2  # noqa: E402
import uvicorn  # noqa: E402
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402

log = logging.getLogger("whisper-server")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

# Friendly names -> faster-whisper model identifiers (CTranslate2 conversions on Hugging Face).
ALIASES = {
    "large-v3-turbo": "large-v3-turbo",
    "large-v3": "large-v3",
    "kotoba-whisper-v2.0": "kotoba-tech/kotoba-whisper-v2.0-faster",
}
MAX_UPLOAD_BYTES = 25 * 1024 * 1024

ALLOWED = [m.strip() for m in os.environ.get("WHISPER_MODELS", "kotoba-whisper-v2.0,large-v3-turbo").split(",") if m.strip()]
DEVICE = os.environ.get("WHISPER_DEVICE", "auto")
if DEVICE == "auto":
    DEVICE = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
COMPUTE_TYPE = os.environ.get("WHISPER_COMPUTE_TYPE", "float16" if DEVICE == "cuda" else "int8")
BEAM_SIZE = int(os.environ.get("WHISPER_BEAM_SIZE", "5"))

_models: dict[str, WhisperModel] = {}
_load_lock = threading.Lock()
_gpu = asyncio.Semaphore(1)  # one transcription at a time on the GPU


def get_model(name: str) -> WhisperModel:
    with _load_lock:
        if name not in _models:
            start = time.monotonic()
            _models[name] = WhisperModel(ALIASES.get(name, name), device=DEVICE, compute_type=COMPUTE_TYPE)
            log.info("loaded %s on %s/%s in %.1fs", name, DEVICE, COMPUTE_TYPE, time.monotonic() - start)
        return _models[name]


def transcribe_file(path: str, model_name: str, language: str, temperature: float, prompt: str | None) -> dict[str, Any]:
    model = get_model(model_name)
    segments, info = model.transcribe(
        path,
        language=language,
        task="transcribe",
        beam_size=BEAM_SIZE,
        temperature=temperature if temperature > 0 else [0.0, 0.2, 0.4],
        initial_prompt=prompt or None,
        condition_on_previous_text=False,
        vad_filter=True,
        without_timestamps=True,
    )
    text = "".join(s.text for s in segments).strip()
    return {"text": text, "language": info.language, "duration": round(info.duration, 3)}


app = FastAPI(title="hanashi whisper server", docs_url=None, redoc_url=None)


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "device": DEVICE, "compute_type": COMPUTE_TYPE, "loaded": sorted(_models)}


@app.get("/v1/models")
def models() -> dict[str, Any]:
    return {"object": "list", "data": [{"id": m, "object": "model", "owned_by": "local"} for m in ALLOWED]}


@app.post("/v1/audio/transcriptions")
async def transcriptions(
    response: Response,
    file: Annotated[UploadFile, File()],
    model: Annotated[str, Form()] = "",
    language: Annotated[str, Form()] = "ja",
    temperature: Annotated[float, Form()] = 0.0,
    response_format: Annotated[str, Form()] = "json",
    prompt: Annotated[str | None, Form()] = None,
) -> Any:
    name = model or ALLOWED[0]
    if name not in ALLOWED:
        raise HTTPException(404, f"model {name!r} is not enabled (WHISPER_MODELS={','.join(ALLOWED)})")
    if response_format not in ("json", "text", "verbose_json"):
        raise HTTPException(400, "response_format must be json, text or verbose_json")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if not data:
        raise HTTPException(400, "empty file")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "file too large")
    request_id = f"whisper-{uuid.uuid4().hex[:16]}"
    response.headers["x-request-id"] = request_id
    with tempfile.NamedTemporaryFile(suffix=os.path.splitext(file.filename or "")[1] or ".bin") as tmp:
        tmp.write(data)
        tmp.flush()
        async with _gpu:
            start = time.monotonic()
            try:
                result = await asyncio.to_thread(transcribe_file, tmp.name, name, language, temperature, prompt)
            except Exception as exc:  # e.g. undecodable audio
                log.warning("transcription failed: %s", type(exc).__name__)
                raise HTTPException(400, f"could not transcribe audio ({type(exc).__name__})") from exc
            elapsed = time.monotonic() - start
    # Content (the transcript) is never logged.
    log.info("transcribed model=%s audio_s=%.2f elapsed_s=%.2f", name, result["duration"], elapsed)
    if response_format == "text":
        return Response(result["text"], media_type="text/plain; charset=utf-8", headers={"x-request-id": request_id})
    return result


def main() -> None:
    get_model(ALLOWED[0])  # fail fast and warm up before accepting requests
    uvicorn.run(
        app,
        host=os.environ.get("WHISPER_HOST", "127.0.0.1"),
        port=int(os.environ.get("WHISPER_PORT", "8090")),
        log_level="warning",
    )


if __name__ == "__main__":
    main()
