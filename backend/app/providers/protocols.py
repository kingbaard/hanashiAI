"""Adapter interfaces (TDD §2.1). Route handlers never call vendor SDKs directly."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Protocol, runtime_checkable

from app.providers.types import (
    AsrResult,
    ConversationContext,
    ConversationReply,
    DictionaryCandidate,
    DictionaryEntry,
    DictionaryProvenance,
    ReplyAnalysisInput,
    ReplyAnalysisOutput,
    SessionAnalysisInput,
    SessionAnalysisOutput,
    SessionTitleInput,
    SessionTitleOutput,
    SynthesizedAudio,
)


@runtime_checkable
class SpeechRecognizer(Protocol):
    async def transcribe(self, audio: bytes, *, mime_type: str, language: str = "ja") -> AsrResult: ...


DeltaCallback = Callable[[str], Awaitable[None]]


@runtime_checkable
class ConversationModel(Protocol):
    async def generate(self, context: ConversationContext) -> ConversationReply: ...

    async def stream(self, context: ConversationContext, on_delta: DeltaCallback) -> ConversationReply:
        """Like ``generate``, but hands each piece of visible reply text to ``on_delta`` as it
        is produced (ADR 005). Returns the complete reply, whose text equals the deltas joined."""
        ...


@runtime_checkable
class AnalysisModel(Protocol):
    async def analyze_reply(self, context: ReplyAnalysisInput) -> ReplyAnalysisOutput: ...

    async def analyze_session(self, context: SessionAnalysisInput) -> SessionAnalysisOutput: ...

    async def title_session(self, context: SessionTitleInput) -> SessionTitleOutput: ...


@runtime_checkable
class SpeechSynthesizer(Protocol):
    async def synthesize(self, text: str, *, voice: str) -> SynthesizedAudio: ...


@runtime_checkable
class DictionaryProvider(Protocol):
    def lookup(
        self,
        *,
        surface: str,
        lemma: str | None = None,
        reading: str | None = None,
        context: str | None = None,
    ) -> list[DictionaryCandidate]: ...

    def search(self, query: str, *, language: str, limit: int = 20) -> list[DictionaryCandidate]: ...

    def get_entry(self, entry_id: str) -> DictionaryEntry | None: ...

    def get_version(self) -> DictionaryProvenance: ...


@runtime_checkable
class AudioStore(Protocol):
    async def put(self, owner_id: str, turn_id: str, blob: bytes, mime_type: str) -> str: ...

    async def read(self, object_key: str) -> tuple[bytes, str]: ...

    async def delete(self, object_key: str) -> None: ...
