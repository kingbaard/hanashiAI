"""Joining PCM WAV chunks (ADR 005: per-sentence TTS audio -> one reply audio)."""

from __future__ import annotations

import io
import wave


class IncompatibleWav(ValueError):
    pass


def concat_wav(chunks: list[bytes]) -> bytes:
    """Concatenate PCM WAV files with identical format. Raises IncompatibleWav otherwise."""
    if not chunks:
        raise IncompatibleWav("no audio")
    params = None
    frames: list[bytes] = []
    for chunk in chunks:
        try:
            with wave.open(io.BytesIO(chunk), "rb") as r:
                p = (r.getnchannels(), r.getsampwidth(), r.getframerate(), r.getcomptype())
                if params is None:
                    params = p
                elif p != params:
                    raise IncompatibleWav("chunks have different audio formats")
                frames.append(r.readframes(r.getnframes()))
        except (wave.Error, EOFError) as exc:
            raise IncompatibleWav(f"not a PCM WAV file: {exc}") from None
    if params is None:
        raise IncompatibleWav("no audio")
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(params[0])
        w.setsampwidth(params[1])
        w.setframerate(params[2])
        w.writeframes(b"".join(frames))
    return out.getvalue()


def wav_duration_ms(data: bytes) -> int | None:
    try:
        with wave.open(io.BytesIO(data), "rb") as r:
            return round(r.getnframes() * 1000 / r.getframerate())
    except (wave.Error, EOFError, ZeroDivisionError):
        return None
