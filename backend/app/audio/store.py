"""Private filesystem ``AudioStore`` (TDD §1: private volume first, S3-compatible later).

Object keys are random (never derived from user input, owner or turn IDs), validated on
every read/delete, and files are written atomically with owner-only permissions. Audio is
served only through owner-checked API endpoints, never as public URLs.
"""

from __future__ import annotations

import asyncio
import os
import re
import secrets
import tempfile
from pathlib import Path

from app.audio.normalize import EXTENSIONS

_MIME_BY_EXTENSION = {ext: mime for mime, ext in EXTENSIONS.items()}
_KEY = re.compile(r"^[0-9a-f]{2}/[0-9a-f]{32}\.(webm|ogg|m4a|wav)$")


class AudioObjectNotFound(Exception):
    pass


class FilesystemAudioStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, key: str) -> Path:
        if not _KEY.fullmatch(key):
            raise AudioObjectNotFound("invalid object key")
        return self.root / key

    def _put_sync(self, blob: bytes, mime_type: str) -> str:
        token = secrets.token_hex(16)
        key = f"{token[:2]}/{token}.{EXTENSIONS[mime_type]}"
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".upload-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(blob)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return key

    async def put(self, owner_id: str, turn_id: str, blob: bytes, mime_type: str) -> str:
        if mime_type not in EXTENSIONS:
            raise ValueError(f"unsupported audio type {mime_type}")
        return await asyncio.to_thread(self._put_sync, blob, mime_type)

    async def read(self, object_key: str) -> tuple[bytes, str]:
        path = self._path(object_key)
        try:
            data = await asyncio.to_thread(path.read_bytes)
        except FileNotFoundError:
            raise AudioObjectNotFound(object_key) from None
        return data, _MIME_BY_EXTENSION[path.suffix.lstrip(".")]

    async def delete(self, object_key: str) -> None:
        await asyncio.to_thread(self._path(object_key).unlink, missing_ok=True)
