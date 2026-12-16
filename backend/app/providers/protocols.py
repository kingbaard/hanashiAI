"""Adapter interfaces (TDD §2.1). Route handlers never call vendor SDKs directly."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Protocol, runtime_checkable

from app.providers.embeddings import Embeddings, Purpose
from app.providers.types import (
    AsrResult,
    CitationCheckInput,
    CitationCheckOutput,
    ConversationContext,
    ConversationReply,
    DictionaryCandidate,
    DictionaryEntry,
    DictionaryProvenance,
    DrillInput,
    DrillOutput,
    FeelingOutput,
    GrammarSuggestionOutput,
    JudgeInput,
    JudgeOutput,
    ObjectivesInput,
    ObjectivesOutput,
    ReplyAnalysisInput,
    ReplyAnalysisOutput,
    SceneManagerInput,
    SceneManagerOutput,
    SessionAnalysisInput,
    SessionAnalysisOutput,
    SessionTitleInput,
    SessionTitleOutput,
    StoryReviewInput,
    StoryReviewOutput,
    StudySuggestionInput,
    StudySuggestionOutput,
    SuggestionInput,
    SuggestionOutput,
    SynthesizedAudio,
    TranslationInput,
    TranslationOutput,
    VoiceCastingInput,
    VoiceCastingOutput,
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

    async def translate(self, context: TranslationInput) -> TranslationOutput: ...

    async def suggest(self, context: SuggestionInput) -> SuggestionOutput: ...

    async def suggest_study(self, context: StudySuggestionInput) -> StudySuggestionOutput:
        """Words worth studying after a session (ADR 032), checked by the caller."""
        ...

    async def suggest_grammar(self, context: StudySuggestionInput) -> GrammarSuggestionOutput:
        """Catalogue grammar points worth practising after a session (ADR 033)."""
        ...

    async def review_story(self, context: StoryReviewInput) -> StoryReviewOutput:
        """The learner's story told again naturally, and tips on telling it (ADR 036)."""
        ...

    async def write_drill(self, context: DrillInput) -> DrillOutput:
        """One grammar exercise with model answers (ADR 033), checked by the caller."""
        ...

    async def judge_drill(self, context: JudgeInput) -> JudgeOutput:
        """Whether a learner's answer to an exercise is right (ADR 033)."""
        ...

    async def check_citations(self, context: CitationCheckInput) -> CitationCheckOutput:
        """Whether each cited dictionary sense supports the feedback citing it (ADR 050)."""
        ...


@runtime_checkable
class SceneManager(Protocol):
    """Keeps a role-play's scene (ADR 009): reads the latest exchange and answers only with
    tool calls, which the server checks and applies. Never speaks to the learner. With
    ``context.narration`` the request is for one narrated line instead (ADR 014)."""

    async def manage(self, context: SceneManagerInput) -> SceneManagerOutput: ...

    async def cast_voice(self, context: VoiceCastingInput) -> VoiceCastingOutput:
        """The voice that fits a partner the learner described (ADR 019)."""
        ...

    async def generate_objectives(self, context: ObjectivesInput) -> ObjectivesOutput:
        """A few objectives for a new session (ADR 011), checked by the caller."""
        ...

    async def feel(self, context: SceneManagerInput) -> FeelingOutput:
        """How the partner feels after their latest reply (ADR 030), checked by the caller."""
        ...


@runtime_checkable
class EmbeddingModel(Protocol):
    """Unit-length text embeddings for the partner's memory (ADR 041)."""

    model_id: str

    async def embed(self, texts: Sequence[str], *, purpose: Purpose) -> Embeddings: ...

    async def aclose(self) -> None: ...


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
