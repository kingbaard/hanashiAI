"""Audio validation/normalization and the private filesystem store (M3)."""

import asyncio
import stat
import wave
from io import BytesIO
from pathlib import Path

import pytest

from app.audio.normalize import AudioRejected, base_mime_type, normalize
from app.audio.store import AudioObjectNotFound, FilesystemAudioStore
from tests.audio_samples import opus, wav


@pytest.mark.parametrize(
    ("data", "expected_ms"),
    [(opus(1.5), 1500), (opus(2.0, "ogg"), 2000), (wav(0.8), 800), (wav(1.0, rate=44_100), 1000)],
    ids=["webm-opus", "ogg-opus", "wav-16k", "wav-44k"],
)
def test_normalizes_to_16k_mono_wav(data: bytes, expected_ms: int) -> None:
    result = normalize(data, max_seconds=60)
    assert abs(result.duration_ms - expected_ms) <= 30
    with wave.open(BytesIO(result.wav)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 16_000)


@pytest.mark.parametrize(
    ("data", "kwargs", "code"),
    [
        (b"", {}, "audio_invalid"),
        (b"definitely not audio" * 50, {}, "audio_invalid"),
        (b"<html><script>alert(1)</script></html>", {}, "audio_invalid"),
        (opus(3.0), {"max_seconds": 2}, "audio_too_long"),
        (opus(0.2), {"min_ms": 300}, "audio_too_short"),
    ],
    ids=["empty", "garbage", "html", "too-long", "too-short"],
)
def test_rejections(data: bytes, kwargs: dict[str, float], code: str) -> None:
    with pytest.raises(AudioRejected) as exc:
        normalize(data, **{"max_seconds": 60, **kwargs})  # type: ignore[arg-type]
    assert exc.value.code == code


@pytest.mark.parametrize(
    ("content_type", "expected"),
    [
        ("audio/webm;codecs=opus", "audio/webm"),
        ("audio/ogg; codecs=opus", "audio/ogg"),
        ("AUDIO/MP4", "audio/mp4"),
        ("audio/x-wav", "audio/wav"),
        ("video/webm", "audio/webm"),
        ("text/plain", None),
        ("application/octet-stream", None),
        (None, None),
    ],
)
def test_base_mime_type(content_type: str | None, expected: str | None) -> None:
    assert base_mime_type(content_type) == expected


async def test_store_roundtrip_random_keys_private_files(tmp_path: Path) -> None:
    store = FilesystemAudioStore(tmp_path)
    key = await store.put("owner", "turn", b"RIFFdata", "audio/wav")
    other = await store.put("owner", "turn", b"RIFFdata", "audio/wav")
    assert key != other and "owner" not in key and "turn" not in key
    assert key.endswith(".wav")
    assert await store.read(key) == (b"RIFFdata", "audio/wav")
    assert stat.S_IMODE((tmp_path / key).stat().st_mode) == 0o600
    await store.delete(key)
    await store.delete(key)  # idempotent
    with pytest.raises(AudioObjectNotFound):
        await store.read(key)
    assert not await asyncio.to_thread(lambda: list(tmp_path.rglob(".upload-*")))


@pytest.mark.parametrize(
    "key", ["../../etc/passwd", "ab/../../x.wav", "/etc/passwd", "ab/cd.wav", "ab/" + "0" * 32 + ".exe"]
)
async def test_store_rejects_untrusted_keys(tmp_path: Path, key: str) -> None:
    store = FilesystemAudioStore(tmp_path)
    with pytest.raises(AudioObjectNotFound):
        await store.read(key)
    with pytest.raises(AudioObjectNotFound):
        await store.delete(key)


async def test_store_rejects_unknown_type(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unsupported"):
        await FilesystemAudioStore(tmp_path).put("o", "t", b"x", "text/html")
