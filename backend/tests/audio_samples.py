"""Real encoded test recordings (Opus in WebM/Ogg, as MediaRecorder produces; PCM WAV)."""

from __future__ import annotations

import io
import math
import wave

import av

RATE = 48_000


def _pcm(seconds: float, rate: int, freq: float = 220.0) -> bytes:
    n = int(seconds * rate)
    return b"".join(
        int(8000 * math.sin(2 * math.pi * freq * i / rate)).to_bytes(2, "little", signed=True)
        for i in range(n)
    )


def wav(seconds: float = 1.0, rate: int = 16_000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(_pcm(seconds, rate))
    return buf.getvalue()


def opus(seconds: float = 1.0, container: str = "webm", freq: float = 220.0) -> bytes:
    """Mono Opus at 48 kHz in a WebM or Ogg container."""
    buf = io.BytesIO()
    with av.open(buf, mode="w", format=container) as out:
        stream = out.add_stream("libopus", rate=RATE, layout="mono")
        pcm = _pcm(seconds, RATE, freq)
        frame_samples = 960
        for start in range(0, len(pcm) // 2, frame_samples):
            chunk = pcm[start * 2 : (start + frame_samples) * 2]
            samples = len(chunk) // 2
            frame = av.AudioFrame(format="s16", layout="mono", samples=samples)
            frame.planes[0].update(chunk + b"\x00" * (frame.planes[0].buffer_size - len(chunk)))
            frame.sample_rate = RATE
            frame.pts = start
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode(None):
            out.mux(packet)
    return buf.getvalue()
