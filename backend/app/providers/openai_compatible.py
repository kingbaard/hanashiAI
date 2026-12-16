"""OpenAI-compatible adapters (ADR 003, ADR 004): Chat Completions for the conversation and
analysis roles and ``/audio/transcriptions`` for ASR.

Work with local servers (Ollama ``/v1``, llama.cpp, vLLM, LM Studio, ``tools/whisper-server``,
Speaches) and hosted OpenAI-compatible APIs. Plain ``httpx``; no vendor SDK.

Retries are NOT done here: the durable job owns bounded retries, so a retried call can
never create a second assistant turn (TDD §5.2).
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from app.domain.scenes import ToolCall
from app.prompts import analysis as analysis_prompt
from app.prompts import citation_check as citation_prompt
from app.prompts import drills as drills_prompt
from app.prompts import feeling as feeling_prompt
from app.prompts import objectives as objectives_prompt
from app.prompts import scene_manager as scene_prompt
from app.prompts import session_summary as summary_prompt
from app.prompts import session_title as title_prompt
from app.prompts import story as story_prompt
from app.prompts import study as study_prompt
from app.prompts import suggestions as suggestions_prompt
from app.prompts import translation as translation_prompt
from app.prompts import voice_casting as voice_prompt
from app.prompts.conversation import PROMPT_VERSION, build_messages
from app.providers.breaker import Breaker, CircuitOpen
from app.providers.chat_client import ChatClient, adapter_model_id
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.http import circuit_open, json_body, make_client, send, status_error
from app.providers.protocols import DeltaCallback
from app.providers.style_models import select_model
from app.providers.types import (
    REPLY_ANALYSIS_SCHEMA_VERSION,
    SESSION_SUMMARY_SCHEMA_VERSION,
    AsrResult,
    Category,
    CategoryAssessment,
    CitationCheckInput,
    CitationCheckOutput,
    CitationVerdict,
    ConversationContext,
    ConversationReply,
    DictionaryRef,
    DrillInput,
    DrillOutput,
    FeedbackItem,
    FeelingOutput,
    GrammarSuggestionOutput,
    JudgeInput,
    JudgeOutput,
    ObjectivesInput,
    ObjectivesOutput,
    ProviderUsage,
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
    StoryTip,
    StudySuggestionInput,
    StudySuggestionOutput,
    SuggestedPoint,
    SuggestedWord,
    Suggestion,
    SuggestionInput,
    SuggestionOutput,
    SummaryPoint,
    TranslationInput,
    TranslationOutput,
    VoiceCastingInput,
    VoiceCastingOutput,
)
from app.streaming.text import ThinkFilter

PROVIDER = "openai_compatible"
# Some local reasoning models emit hidden reasoning inline; it is never shown to learners.
_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL)
# Some models wrap JSON in a Markdown code fence even in JSON mode.
_FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


class OpenAICompatibleConversationModel:
    role = "conversation"

    def __init__(
        self,
        *,
        base_url: str,
        model_id: str,
        api_key: str | None,
        timeout_seconds: float,
        max_tokens: int,
        temperature: float,
        style_models: dict[str, str] | None = None,
        level_adapters: dict[str, str] | None = None,
        blend_adapters: bool = False,
        reasoning_effort: str | None = None,
        thinking_effort: str | None = None,
        thinking_tokens: int = 2000,
        thinking_timeout_seconds: float = 90.0,
        llama_server: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
        breaker: Breaker | None = None,
    ) -> None:
        self.model_id = model_id
        # A learner who chose a slower, thinking partner (``context.thinking``): the effort sent
        # instead, with room for the hidden reasoning and more time. None: not offered.
        self.thinking_effort = thinking_effort
        self._thinking_tokens = thinking_tokens
        self._thinking_timeout = thinking_timeout_seconds
        self._style_models = dict(style_models or {})
        self._level_adapters = dict(level_adapters or {})
        self._blend_adapters = blend_adapters
        self._llama_server = llama_server
        # Sent as ``reasoning_effort`` when set ("none" keeps a thinking model from deliberating
        # before a live reply; ADR 010); omitted otherwise.
        self._extra = {"reasoning_effort": reasoning_effort} if reasoning_effort else {}
        self._timeout_seconds = timeout_seconds
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._client = ChatClient(
            role=self.role,
            provider=PROVIDER,
            base_url=base_url,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            llama_server=llama_server,
            transport=transport,
            breaker=breaker,
        )

    def _error(self, code: ProviderErrorCode, message: str) -> ProviderError:
        return ProviderError(code, role=self.role, provider=PROVIDER, message=message)

    async def aclose(self) -> None:
        await self._client.aclose()

    def _select(self, context: ConversationContext) -> tuple[str, tuple[str, ...]]:
        """The model name to ask for and the LoRA adapters to switch on."""
        return select_model(
            self.model_id,
            style=context.speaking_style,
            level=context.skill_level,
            style_models=self._style_models,
            level_adapters=self._level_adapters,
            blend=self._blend_adapters,
            llama_server=self._llama_server,
            provider=PROVIDER,
        )

    def _thinks(self, context: ConversationContext) -> bool:
        return context.thinking and self.thinking_effort is not None

    def _body(self, context: ConversationContext, requested: str, *, stream: bool) -> dict[str, Any]:
        thinks = self._thinks(context)
        return {
            "model": requested,
            "messages": build_messages(context),
            # The hidden reasoning counts against max_tokens: room for it, or the reply is cut off.
            "max_tokens": self._max_tokens + (self._thinking_tokens if thinks else 0),
            "temperature": self._temperature,
            "stream": stream,
            **({"stream_options": {"include_usage": True}} if stream else {}),
            **self._extra,
            **({"reasoning_effort": self.thinking_effort} if thinks else {}),
        }

    async def generate(self, context: ConversationContext) -> ConversationReply:
        requested, adapters = self._select(context)
        body = self._body(context, requested, stream=False)
        response = await self._client.post(
            body, adapters=adapters, time_limit=self._thinking_timeout if self._thinks(context) else None
        )
        data = json_body(response, role=self.role, provider=PROVIDER)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "unexpected response shape") from None
        if not isinstance(content, str):
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "content is not text")
        text = _THINK_BLOCK.sub("", content).strip()
        if not text:
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "empty reply")

        usage: dict[str, Any] = data.get("usage") or {}
        return ConversationReply(
            text=text,
            provider=PROVIDER,
            model_id=adapter_model_id(str(data.get("model") or requested), adapters),
            prompt_version=PROMPT_VERSION,
            provider_request_id=response.headers.get("x-request-id") or data.get("id"),
            usage=ProviderUsage(
                input_units=usage.get("prompt_tokens"),
                output_units=usage.get("completion_tokens"),
                unit="tokens",
            )
            if usage
            else None,
        )

    async def stream(self, context: ConversationContext, on_delta: DeltaCallback) -> ConversationReply:
        """Server-sent Chat Completions stream (``stream: true``). The whole call is bounded by
        the conversation timeout, not just each read."""
        requested, adapters = self._select(context)
        body = self._body(context, requested, stream=True)
        limit = self._thinking_timeout if self._thinks(context) else self._timeout_seconds
        think = ThinkFilter()
        parts: list[str] = []
        usage: dict[str, Any] = {}
        model, request_id = requested, None

        async def emit(text: str) -> None:
            if text:
                parts.append(text)
                await on_delta(text)

        try:
            async with asyncio.timeout(limit):
                async with await self._client.stream(
                    body, adapters=adapters, time_limit=limit if self._thinks(context) else None
                ) as response:
                    code = status_error(response.status_code)
                    if code is not None:
                        raise self._error(code, f"HTTP {response.status_code}")
                    request_id = response.headers.get("x-request-id")
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            event = json.loads(data)
                        except ValueError:
                            event = None
                        if not isinstance(event, dict):
                            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "bad stream event")
                        model = str(event.get("model") or model)
                        request_id = request_id or event.get("id")
                        usage = event.get("usage") or usage
                        choices = event.get("choices") or []
                        delta = (choices[0].get("delta") or {}).get("content") if choices else None
                        if isinstance(delta, str):
                            await emit(think.feed(delta))
        except TimeoutError:
            raise self._error(ProviderErrorCode.TIMEOUT, "stream timed out") from None
        except CircuitOpen as exc:
            raise circuit_open(exc, role=self.role, provider=PROVIDER) from None
        except httpx.TimeoutException:
            raise self._error(ProviderErrorCode.TIMEOUT, "request timed out") from None
        except httpx.TransportError as exc:
            raise self._error(ProviderErrorCode.UNAVAILABLE, type(exc).__name__) from None
        await emit(think.flush())

        text = "".join(parts).strip()
        if not text:
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "empty reply")
        return ConversationReply(
            text=text,
            provider=PROVIDER,
            model_id=adapter_model_id(model, adapters),
            prompt_version=PROMPT_VERSION,
            provider_request_id=request_id,
            usage=ProviderUsage(
                input_units=usage.get("prompt_tokens"),
                output_units=usage.get("completion_tokens"),
                unit="tokens",
            )
            if usage
            else None,
        )


class OpenAICompatibleSpeechRecognizer:
    """``POST {base}/audio/transcriptions`` (multipart). The backend sends normalized WAV.

    No prompt is sent: a prompt biases Whisper-family models toward its own wording, and the
    learner's mistakes must survive transcription (ADR 004). An empty transcript is returned
    as-is; the caller decides that it means "no speech".
    """

    role = "asr"

    def __init__(
        self,
        *,
        base_url: str,
        model_id: str,
        api_key: str | None,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
        breaker: Breaker | None = None,
    ) -> None:
        self.model_id = model_id
        self._client = make_client(
            base_url, timeout_seconds=timeout_seconds, api_key=api_key, transport=transport, breaker=breaker
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def transcribe(self, audio: bytes, *, mime_type: str, language: str = "ja") -> AsrResult:
        extension = {"audio/wav": "wav", "audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a"}.get(
            mime_type, "bin"
        )
        response = await send(
            self._client.post(
                "audio/transcriptions",
                files={"file": (f"turn.{extension}", audio, mime_type)},
                data={
                    "model": self.model_id,
                    "language": language,
                    "temperature": "0",
                    "response_format": "json",
                },
            ),
            role=self.role,
            provider=PROVIDER,
        )
        data = json_body(response, role=self.role, provider=PROVIDER)
        text = data.get("text") if isinstance(data, dict) else None
        if not isinstance(text, str):
            raise ProviderError(
                ProviderErrorCode.INVALID_RESPONSE, role=self.role, provider=PROVIDER, message="no text field"
            )
        duration = data.get("duration")
        return AsrResult(
            text=text.strip(),
            language=str(data.get("language") or language),
            provider=PROVIDER,
            model_id=self.model_id,
            provider_request_id=response.headers.get("x-request-id"),
            usage=ProviderUsage(input_units=round(duration), unit="seconds")
            if isinstance(duration, int | float)
            else None,
        )


class OpenAICompatibleAnalysisModel:
    """Reply analysis over Chat Completions with structured JSON output (M6, TDD §6.1).

    Sends the versioned policy prompt (``app.prompts.analysis``) with ``response_format`` set to
    the strict JSON schema (``json_schema``) or plain JSON mode (``json_object``) for servers
    without schema support. The answer is validated with Pydantic regardless of what the server
    promises. One repair request is allowed for malformed output; a second failure raises
    ``INVALID_RESPONSE``, which the job records as a failed analysis (no further retries).
    Items the model marks ``confident: false`` arrive ``abstained``. Spans, IDs and dictionary
    references are settled by server-side verification, not trusted from the model.
    """

    role = "analysis"

    def __init__(
        self,
        *,
        base_url: str,
        model_id: str,
        api_key: str | None,
        timeout_seconds: float,
        max_tokens: int,
        temperature: float,
        response_format: str = "json_schema",
        reasoning_effort: str | None = None,
        title_reasoning_effort: str | None = None,
        summary_reasoning_effort: str | None = None,
        llama_server: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
        breaker: Breaker | None = None,
    ) -> None:
        self.model_id = model_id
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._response_format = response_format
        # Sent as ``reasoning_effort`` when set (e.g. "none" turns off a thinking model's hidden
        # reasoning on Ollama); omitted otherwise, so servers that do not know it are unaffected.
        self._reasoning_effort = reasoning_effort
        self._title_reasoning_effort = title_reasoning_effort or reasoning_effort
        self._summary_reasoning_effort = summary_reasoning_effort or reasoning_effort
        self._client = ChatClient(
            role=self.role,
            provider=PROVIDER,
            base_url=base_url,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            llama_server=llama_server,
            transport=transport,
            breaker=breaker,
        )

    def _error(self, code: ProviderErrorCode, message: str) -> ProviderError:
        return ProviderError(code, role=self.role, provider=PROVIDER, message=message)

    async def aclose(self) -> None:
        await self._client.aclose()

    def _format(self, name: str, schema: dict[str, Any]) -> dict[str, Any]:
        if self._response_format == "json_object":
            return {"type": "json_object"}
        return {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}

    async def _complete(
        self,
        messages: list[dict[str, str]],
        response_format: dict[str, Any],
        reasoning_effort: str | None,
        temperature: float | None = None,
    ) -> tuple[str, dict[str, Any], httpx.Response]:
        body = {
            "model": self.model_id,
            "messages": messages,
            "max_tokens": self._max_tokens,
            "temperature": self._temperature if temperature is None else temperature,
            "stream": False,
            "response_format": response_format,
            **({"reasoning_effort": reasoning_effort} if reasoning_effort else {}),
        }
        response = await self._client.post(body)
        data = json_body(response, role=self.role, provider=PROVIDER)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "unexpected response shape") from None
        if not isinstance(content, str):
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "content is not text")
        return content, data, response

    @staticmethod
    def _parse[W: BaseModel](content: str, wire_type: type[W]) -> W:
        text = _THINK_BLOCK.sub("", content).strip()
        fenced = _FENCE.fullmatch(text)
        if fenced:
            text = fenced.group(1)
        return wire_type.model_validate_json(text)

    async def _structured[W: BaseModel](
        self,
        messages: list[dict[str, str]],
        wire_type: type[W],
        name: str,
        schema: dict[str, Any],
        *,
        reasoning_effort: str | None = None,
        temperature: float | None = None,
    ) -> tuple[W, dict[str, Any], ProviderUsage | None]:
        """One structured answer, with at most one repair request for invalid output."""
        response_format = self._format(name, schema)
        usage: dict[str, Any] = {}
        for attempt in range(2):  # the answer, then at most one repair
            content, data, _ = await self._complete(
                messages, response_format, reasoning_effort or self._reasoning_effort, temperature
            )
            for key, value in (data.get("usage") or {}).items():
                if isinstance(value, int):
                    usage[key] = usage.get(key, 0) + value
            try:
                wire = self._parse(content, wire_type)
            except ValidationError as exc:
                if attempt == 1:
                    raise self._error(
                        ProviderErrorCode.INVALID_RESPONSE, f"{name} output invalid after one repair"
                    ) from None
                error = "; ".join(
                    f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:5]
                )
                messages = [*messages, {"role": "assistant", "content": content[:8000]}]
                messages.append(analysis_prompt.repair_message(error))
                continue
            totals = (
                ProviderUsage(
                    input_units=usage.get("prompt_tokens"),
                    output_units=usage.get("completion_tokens"),
                    unit="tokens",
                )
                if usage
                else None
            )
            return wire, data, totals
        raise self._error(ProviderErrorCode.INVALID_RESPONSE, f"no {name} output")  # unreachable

    async def analyze_reply(self, context: ReplyAnalysisInput) -> ReplyAnalysisOutput:
        wire, data, usage = await self._structured(
            analysis_prompt.build_messages(context),
            analysis_prompt.WireOutput,
            "reply_analysis",
            analysis_prompt.json_schema(),
        )

        def assessment(category: Category, a: analysis_prompt.WireAssessment) -> CategoryAssessment:
            return CategoryAssessment(
                status=a.status,
                rationale=a.rationale,
                items=tuple(
                    FeedbackItem(
                        id=f"{category}-{n}",
                        category=category,
                        disposition=i.disposition,
                        verification_state="accepted" if i.confident else "abstained",
                        original_text=i.quote,
                        suggestion=i.suggestion or None,
                        explanation=i.explanation,
                        lexical_kind=i.lexical_kind if category == "loanword_usage" else None,
                        usage_status=i.usage_status if category == "loanword_usage" else None,
                        partner_question=(i.partner_question or None)
                        if category == "responsiveness"
                        else None,
                        dictionary_refs=tuple(
                            DictionaryRef(
                                entry_id=r.entry_id,
                                sense_index=r.sense_index,
                                dataset_version=context.dictionary_version or "unknown",
                            )
                            for r in i.dictionary_refs
                            if r.sense_index >= 1 and len(r.entry_id) <= 40
                        ),
                    )
                    for n, i in enumerate(a.items, start=1)
                ),
            )

        return ReplyAnalysisOutput(
            grammar=assessment("grammar", wire.grammar),
            naturalness=assessment("naturalness", wire.naturalness),
            register_=assessment("register", wire.register_),
            loanword_usage=assessment("loanword_usage", wire.loanword_usage),
            responsiveness=assessment("responsiveness", wire.responsiveness),
            provider=PROVIDER,
            model_id=str(data.get("model") or self.model_id),
            prompt_version=analysis_prompt.PROMPT_VERSION,
            schema_version=REPLY_ANALYSIS_SCHEMA_VERSION,
            usage=usage,
        )

    async def analyze_session(self, context: SessionAnalysisInput) -> SessionAnalysisOutput:
        """Conversation summary (M8, TDD §6.3). Reply labels are checked by the caller."""
        wire, data, usage = await self._structured(
            summary_prompt.build_messages(context),
            summary_prompt.WireSummary,
            "session_summary",
            summary_prompt.json_schema(),
            reasoning_effort=self._summary_reasoning_effort,
        )
        return SessionAnalysisOutput(
            recap=wire.recap,
            topics=tuple(wire.topics[:5]),
            strengths=tuple(SummaryPoint(text=s.text, replies=tuple(s.replies)) for s in wire.strengths[:3]),
            provider=PROVIDER,
            model_id=str(data.get("model") or self.model_id),
            prompt_version=summary_prompt.PROMPT_VERSION,
            schema_version=SESSION_SUMMARY_SCHEMA_VERSION,
            usage=usage,
        )

    async def title_session(self, context: SessionTitleInput) -> SessionTitleOutput:
        """A short session-list title. Uses ``title_reasoning_effort`` (titles need no
        deliberation, so a thinking model can skip it here)."""
        wire, data, usage = await self._structured(
            title_prompt.build_messages(context),
            title_prompt.WireTitle,
            "session_title",
            title_prompt.json_schema(),
            reasoning_effort=self._title_reasoning_effort,
        )
        title = title_prompt.clean_title(wire.title)
        if title is None:
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "empty title")
        return SessionTitleOutput(
            title=title,
            provider=PROVIDER,
            model_id=str(data.get("model") or self.model_id),
            prompt_version=title_prompt.PROMPT_VERSION,
            usage=usage,
        )

    async def translate(self, context: TranslationInput) -> TranslationOutput:
        """An English translation of one AI reply (ADR 028); as quick as a title."""
        wire, data, usage = await self._structured(
            translation_prompt.build_messages(context),
            translation_prompt.WireTranslation,
            "reply_translation",
            translation_prompt.json_schema(),
            reasoning_effort=self._title_reasoning_effort,
        )
        return TranslationOutput(
            text=wire.translation,
            provider=PROVIDER,
            model_id=str(data.get("model") or self.model_id),
            prompt_version=translation_prompt.PROMPT_VERSION,
            usage=usage,
        )

    async def suggest(self, context: SuggestionInput) -> SuggestionOutput:
        """What the learner could say next, or ways to say something (ADR 029)."""
        wire, data, usage = await self._structured(
            suggestions_prompt.build_messages(context),
            suggestions_prompt.WireSuggestions,
            "suggestions",
            suggestions_prompt.json_schema(),
            reasoning_effort=self._title_reasoning_effort,
            temperature=suggestions_prompt.TEMPERATURE,
        )
        return SuggestionOutput(
            items=tuple(Suggestion(ja=s.ja, en=s.en) for s in wire.suggestions[: suggestions_prompt.COUNT]),
            provider=PROVIDER,
            model_id=str(data.get("model") or self.model_id),
            prompt_version=suggestions_prompt.PROMPT_VERSION,
            usage=usage,
        )

    async def suggest_study(self, context: StudySuggestionInput) -> StudySuggestionOutput:
        """Words to study after a session (ADR 032); the caller checks them against the dictionary."""
        wire, data, usage = await self._structured(
            study_prompt.build_messages(context),
            study_prompt.WireWords,
            "study_words",
            study_prompt.json_schema(),
        )
        return StudySuggestionOutput(
            words=tuple(
                SuggestedWord(word=w.word, reading=w.reading, meaning=w.meaning, reason=w.reason, turn=w.turn)
                for w in wire.words[: study_prompt.MAX_WORDS]
            ),
            provider=PROVIDER,
            model_id=str(data.get("model") or self.model_id),
            prompt_version=study_prompt.PROMPT_VERSION,
            usage=usage,
        )

    async def suggest_grammar(self, context: StudySuggestionInput) -> GrammarSuggestionOutput:
        """Grammar to practise after a session (ADR 033); the caller checks the IDs."""
        wire, data, usage = await self._structured(
            drills_prompt.grammar_messages(context),
            drills_prompt.WirePoints,
            "study_grammar",
            drills_prompt.grammar_schema(),
        )
        return GrammarSuggestionOutput(
            points=tuple(
                SuggestedPoint(id=p.id, reason=p.reason, turn=p.turn)
                for p in wire.points[: drills_prompt.MAX_POINTS]
            ),
            provider=PROVIDER,
            model_id=str(data.get("model") or self.model_id),
            prompt_version=drills_prompt.GRAMMAR_PROMPT_VERSION,
            usage=usage,
        )

    async def review_story(self, context: StoryReviewInput) -> StoryReviewOutput:
        """The story told again and tips (ADR 036); the caller checks the quotes."""
        wire, data, usage = await self._structured(
            story_prompt.messages(context), story_prompt.WireStory, "story_review", story_prompt.schema()
        )
        return StoryReviewOutput(
            polished=wire.polished,
            tips=tuple(
                StoryTip(kind=t.kind, tip=t.tip, quote=t.quote, better=t.better)
                for t in wire.tips[: story_prompt.MAX_TIPS]
            ),
            provider=PROVIDER,
            model_id=str(data.get("model") or self.model_id),
            prompt_version=story_prompt.STORY_PROMPT_VERSION,
            usage=usage,
        )

    async def write_drill(self, context: DrillInput) -> DrillOutput:
        """One grammar exercise (ADR 033); the caller checks it before showing it."""
        wire, data, usage = await self._structured(
            drills_prompt.drill_messages(context),
            drills_prompt.WireDrill,
            "grammar_drill",
            drills_prompt.drill_schema(),
            temperature=drills_prompt.WRITE_TEMPERATURE,
        )
        return DrillOutput(
            prompt=wire.prompt,
            answers=tuple(wire.answers),
            translation=wire.translation,
            hint=wire.hint,
            provider=PROVIDER,
            model_id=str(data.get("model") or self.model_id),
            prompt_version=drills_prompt.WRITE_PROMPT_VERSION,
            usage=usage,
        )

    async def judge_drill(self, context: JudgeInput) -> JudgeOutput:
        """Whether an answer that is not a model answer is right (ADR 033)."""
        wire, data, usage = await self._structured(
            drills_prompt.judge_messages(context),
            drills_prompt.WireJudge,
            "drill_verdict",
            drills_prompt.judge_schema(),
        )
        return JudgeOutput(
            verdict=wire.verdict,
            uses_point=wire.uses_point,
            fits_task=wire.fits_task,
            explanation=wire.explanation,
            corrected=wire.corrected,
            provider=PROVIDER,
            model_id=str(data.get("model") or self.model_id),
            prompt_version=drills_prompt.JUDGE_PROMPT_VERSION,
            usage=usage,
        )

    async def check_citations(self, context: CitationCheckInput) -> CitationCheckOutput:
        """Whether each cited dictionary sense supports the feedback citing it (ADR 050)."""
        wire, data, usage = await self._structured(
            citation_prompt.messages(context),
            citation_prompt.WireCitationCheck,
            "citation_check",
            citation_prompt.schema(),
            temperature=0.0,
        )
        return CitationCheckOutput(
            verdicts=tuple(CitationVerdict(key=v.key, verdict=v.verdict) for v in wire.verdicts),
            provider=PROVIDER,
            model_id=str(data.get("model") or self.model_id),
            prompt_version=citation_prompt.PROMPT_VERSION,
            usage=usage,
        )


# Tool calls some local models write as text instead of using the tool channel:
# ``<tool_call>{"name": ..., "arguments": {...}}</tool_call>`` or ``name {"arg": ...}``.
_TEXT_TOOL_TAG = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)
_TEXT_TOOL_BARE = re.compile(r"\b([a-z_]+)\s*(\{[^{}]*\})")


def _text_tool_calls(content: str, names: set[str]) -> list[ToolCall]:
    calls: list[ToolCall] = []
    for raw in _TEXT_TOOL_TAG.findall(content):
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("name") in names and isinstance(obj.get("arguments", {}), dict):
            calls.append(ToolCall(name=obj["name"], arguments=obj.get("arguments") or {}))
    if calls:
        return calls
    for name, raw in _TEXT_TOOL_BARE.findall(content):
        if name not in names:
            continue
        try:
            args = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(args, dict):
            calls.append(ToolCall(name=name, arguments=args))
    return calls


class OpenAICompatibleSceneManager:
    """Scene manager over Chat Completions with function tools (ADR 009). Returns the calls
    unchecked: ``app.domain.scenes.apply_calls`` validates and applies them."""

    role = "scene_manager"

    def __init__(
        self,
        *,
        base_url: str,
        model_id: str,
        api_key: str | None,
        timeout_seconds: float,
        temperature: float = 0.0,
        reasoning_effort: str | None = None,
        llama_server: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
        breaker: Breaker | None = None,
    ) -> None:
        self.model_id = model_id
        self._temperature = temperature
        self._reasoning_effort = reasoning_effort
        self._client = ChatClient(
            role=self.role,
            provider=PROVIDER,
            base_url=base_url,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            llama_server=llama_server,
            transport=transport,
            breaker=breaker,
        )

    def _error(self, code: ProviderErrorCode, message: str) -> ProviderError:
        return ProviderError(code, role=self.role, provider=PROVIDER, message=message)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def manage(self, context: SceneManagerInput) -> SceneManagerOutput:
        body: dict[str, Any] = {
            "model": self.model_id,
            "messages": scene_prompt.build_messages(context),
            "tools": list(context.tools),
            "temperature": scene_prompt.NARRATION_TEMPERATURE
            if context.narration or context.action or context.direction
            else self._temperature,
            "max_tokens": 400,
            "stream": False,
            # A /poke must do something (ADR 037): the model may not answer without a call.
            **({"tool_choice": "required"} if context.poked else {}),
            **({"reasoning_effort": self._reasoning_effort} if self._reasoning_effort else {}),
        }
        response = await self._client.post(body)
        data = json_body(response, role=self.role, provider=PROVIDER)
        try:
            message = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "unexpected response shape") from None
        if not isinstance(message, dict):
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "unexpected message shape")
        names = {str(t["function"]["name"]) for t in context.tools}  # type: ignore[index]
        calls: list[ToolCall] = []
        for raw in message.get("tool_calls") or []:
            fn = raw.get("function") if isinstance(raw, dict) else None
            if not isinstance(fn, dict) or not isinstance(fn.get("name"), str):
                continue
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args) if args.strip() else {}
                except json.JSONDecodeError:
                    args = {"_unparsed": args[:200]}
            calls.append(ToolCall(name=fn["name"], arguments=args if isinstance(args, dict) else {}))
        if not calls and isinstance(message.get("content"), str):
            calls = _text_tool_calls(message["content"], names)
        usage: dict[str, Any] = data.get("usage") or {}
        return SceneManagerOutput(
            calls=tuple(calls),
            provider=PROVIDER,
            model_id=str(data.get("model") or self.model_id),
            prompt_version=scene_prompt.ACT_PROMPT_VERSION
            if context.direction and context.acting
            else scene_prompt.DIRECTION_PROMPT_VERSION
            if context.direction
            else scene_prompt.NARRATION_PROMPT_VERSION
            if context.narration
            else scene_prompt.LOCATE_PROMPT_VERSION
            if context.locate
            else scene_prompt.POKE_PROMPT_VERSION
            if context.action and context.poked
            else scene_prompt.RESPOND_PROMPT_VERSION
            if context.action and context.responding
            else scene_prompt.ACTION_PROMPT_VERSION
            if context.action
            else scene_prompt.MOVES_PROMPT_VERSION
            if context.moves
            else scene_prompt.PROMPT_VERSION,
            usage=ProviderUsage(
                input_units=usage.get("prompt_tokens"),
                output_units=usage.get("completion_tokens"),
                unit="tokens",
            )
            if usage
            else None,
        )

    async def generate_objectives(self, context: ObjectivesInput) -> ObjectivesOutput:
        """Objectives for a new session (ADR 011) as structured JSON, unchecked: the caller
        cleans them and falls back to templates."""
        parsed, model_id, usage = await self._json(
            "objectives",
            objectives_prompt.build_messages(context),
            objectives_prompt.json_schema(),
            temperature=objectives_prompt.TEMPERATURE,
            max_tokens=400,
        )
        items = parsed.get("objectives")
        if not isinstance(items, list):
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "no objectives list")
        return ObjectivesOutput(
            texts=tuple(str(i) for i in items if isinstance(i, str)),
            provider=PROVIDER,
            model_id=model_id,
            prompt_version=objectives_prompt.PROMPT_VERSION,
            usage=usage,
        )

    async def feel(self, context: SceneManagerInput) -> FeelingOutput:
        """How the partner feels after their latest reply (ADR 030); the caller checks it."""
        parsed, model_id, usage = await self._json(
            "feeling",
            feeling_prompt.build_messages(context),
            feeling_prompt.json_schema(),
            temperature=0,
            max_tokens=20,
        )
        return FeelingOutput(
            feeling=str(parsed.get("feeling")),
            provider=PROVIDER,
            model_id=model_id,
            prompt_version=feeling_prompt.PROMPT_VERSION,
            usage=usage,
        )

    async def cast_voice(self, context: VoiceCastingInput) -> VoiceCastingOutput:
        """The voice for a partner the learner described (ADR 019); the caller checks the ID."""
        parsed, model_id, usage = await self._json(
            "voice",
            voice_prompt.build_messages(context),
            voice_prompt.json_schema(context),
            temperature=0,
            max_tokens=50,
        )
        return VoiceCastingOutput(
            voice=str(parsed.get("voice")),
            provider=PROVIDER,
            model_id=model_id,
            prompt_version=voice_prompt.PROMPT_VERSION,
            usage=usage,
        )

    async def _json(
        self,
        name: str,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        *,
        temperature: float,
        max_tokens: int,
    ) -> tuple[dict[str, Any], str, ProviderUsage | None]:
        """One request answered with a JSON object: the object, the model ID and the usage."""
        body: dict[str, Any] = {
            "model": self.model_id,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": name, "strict": True, "schema": schema},
            },
            **({"reasoning_effort": self._reasoning_effort} if self._reasoning_effort else {}),
        }
        response = await self._client.post(body)
        data = json_body(response, role=self.role, provider=PROVIDER)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "unexpected response shape") from None
        if not isinstance(content, str):
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "content is not text")
        text = _THINK_BLOCK.sub("", content).strip()
        fenced = _FENCE.fullmatch(text)
        try:
            parsed = json.loads(fenced.group(1) if fenced else text)
        except json.JSONDecodeError:
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, f"{name}: not JSON") from None
        if not isinstance(parsed, dict):
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, f"{name}: not an object")
        usage: dict[str, Any] = data.get("usage") or {}
        return (
            parsed,
            str(data.get("model") or self.model_id),
            ProviderUsage(
                input_units=usage.get("prompt_tokens"),
                output_units=usage.get("completion_tokens"),
                unit="tokens",
            )
            if usage
            else None,
        )
