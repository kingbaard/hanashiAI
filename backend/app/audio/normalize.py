"""Validate and normalize recorded audio (TDD §5, FR-010).

The declared MIME type is only a hint: every upload is fully decoded with PyAV (bundled
FFmpeg), so the measured duration and validity do not depend on client metadata
(MediaRecorder WebM files often carry no duration). Providers receive one simple format:
16 kHz, mono, 16-bit PCM WAV.
"""

from __future__ import annotations

import io
import wave
from dataclasses import dataclass

import av
import av.error

TARGET_RATE = 16_000
# Base MIME types accepted from browsers (MediaRecorder: Chrome/Edge WebM, Firefox Ogg,
# newer Chrome MP4) plus WAV for tools and tests.
ALLOWED_MIME_TYPES = frozenset({"audio/webm", "audio/ogg", "audio/mp4", "audio/wav"})
_MIME_ALIASES = {"audio/x-wav": "audio/wav", "audio/wave": "audio/wav", "video/webm": "audio/webm"}
EXTENSIONS = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/wav": "wav"}


class AudioRejected(Exception):
    """The upload is not acceptable audio. ``code`` is a stable API error code."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class NormalizedAudio:
    wav: bytes
    duration_ms: int


def base_mime_type(content_type: str | None) -> str | None:
    """``audio/webm;codecs=opus`` -> ``audio/webm``; None if not an accepted type."""
    if not content_type:
        return None
    base = content_type.split(";", 1)[0].strip().lower()
    base = _MIME_ALIASES.get(base, base)
    return base if base in ALLOWED_MIME_TYPES else None


def normalize(data: bytes, *, max_seconds: float, min_ms: int = 0) -> NormalizedAudio:
    """Decode any supported container to 16 kHz mono s16 WAV. CPU-bound: call via a thread.

    Raises ``AudioRejected`` with code ``audio_invalid``, ``audio_too_long`` or ``audio_too_short``.
    """
    if not data:
        raise AudioRejected("audio_invalid", "the recording is empty")
    max_samples = int(max_seconds * TARGET_RATE)
    pcm = bytearray()
    try:
        with av.open(io.BytesIO(data), mode="r") as container:
            if not container.streams.audio:
                raise AudioRejected("audio_invalid", "the file contains no audio track")
            stream = container.streams.audio[0]
            resampler = av.AudioResampler(format="s16", layout="mono", rate=TARGET_RATE)
            for frame in container.decode(stream):
                for out in resampler.resample(frame):
                    pcm += bytes(out.planes[0])[: out.samples * 2]
                if len(pcm) // 2 > max_samples:
                    raise AudioRejected(
                        "audio_too_long", f"recordings are limited to {max_seconds:g} seconds"
                    )
            for out in resampler.resample(None):
                pcm += bytes(out.planes[0])[: out.samples * 2]
    except AudioRejected:
        raise
    except (av.error.FFmpegError, ValueError, IndexError) as exc:
        raise AudioRejected("audio_invalid", "the recording could not be decoded") from exc

    samples = len(pcm) // 2
    if samples > max_samples:
        raise AudioRejected("audio_too_long", f"recordings are limited to {max_seconds:g} seconds")
    duration_ms = samples * 1000 // TARGET_RATE
    if samples == 0 or duration_ms < min_ms:
        raise AudioRejected("audio_too_short", "the recording is too short")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TARGET_RATE)
        w.writeframes(bytes(pcm[: samples * 2]))
    return NormalizedAudio(wav=buf.getvalue(), duration_ms=duration_ms)
