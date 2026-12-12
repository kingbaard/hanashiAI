"""Local Style-Bert-VITS2 speech server for hanashiAI (experimental, ADR 031).

    GET  /voices                      -> [{"id", "styles"}]
    POST /synthesize {text, voice, style?, style_weight?} -> audio/wav

Every voice folder under ``models/voices`` (config.json, *.safetensors, style_vectors.npy) is
loaded at start, with the Japanese BERT in ``models/bert``. Binds to 127.0.0.1 only.
"""

from __future__ import annotations

import io
import os
import threading
from pathlib import Path

import soundfile as sf
import torch
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from style_bert_vits2.constants import Languages
from style_bert_vits2.nlp import bert_models
from style_bert_vits2.tts_model import TTSModel

HERE = Path(__file__).parent
BERT = HERE / "models" / "bert" / "deberta-v2-large-japanese-char-wwm"
VOICES = HERE / "models" / "voices"
DEVICE = os.environ.get("SBV2_DEVICE", "cuda" if torch.cuda.is_available() else "cpu")

bert_models.load_model(Languages.JP, str(BERT))
bert_models.load_tokenizer(Languages.JP, str(BERT))


def _load(folder: Path) -> TTSModel:
    weights = sorted(folder.glob("*.safetensors"))[-1]
    return TTSModel(
        model_path=weights,
        config_path=folder / "config.json",
        style_vec_path=folder / "style_vectors.npy",
        device=DEVICE,
    )


MODELS = {f.name: _load(f) for f in sorted(VOICES.iterdir()) if (f / "config.json").exists()}
for model in MODELS.values():
    model.load()
LOCK = threading.Lock()  # one synthesis at a time on the GPU

app = FastAPI(title="hanashi sbv2")


class Synthesis(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    voice: str
    style: str = "Neutral"
    style_weight: float = Field(default=1.0, ge=0, le=10)


@app.get("/voices")
def voices() -> list[dict[str, object]]:
    return [{"id": name, "styles": list(m.hyper_parameters.data.style2id)} for name, m in MODELS.items()]


@app.post("/synthesize")
def synthesize(body: Synthesis) -> Response:
    model = MODELS.get(body.voice)
    if model is None:
        raise HTTPException(404, f"unknown voice {body.voice}")
    if body.style not in model.hyper_parameters.data.style2id:
        raise HTTPException(422, f"unknown style {body.style}")
    with LOCK:
        rate, audio = model.infer(text=body.text, style=body.style, style_weight=body.style_weight)
    out = io.BytesIO()
    sf.write(out, audio, rate, format="WAV", subtype="PCM_16")
    return Response(out.getvalue(), media_type="audio/wav")


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("SBV2_PORT", "8096")))
