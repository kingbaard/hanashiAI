"""Deterministic fake adapters backed by ``fixtures.json``.

These are MOCKS for development and CI. They do not perform speech recognition,
Japanese analysis, synthesis or real dictionary lookup, and configuration
validation forbids them in production.
"""

from __future__ import annotations

import hashlib
import io
import json
import secrets
import wave
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.domain.objectives import TEMPLATES
from app.domain.scenes import ToolCall
from app.domain.voices import Voice
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.protocols import DeltaCallback
from app.providers.style_models import model_for_style
from app.providers.types import (
    REPLY_ANALYSIS_SCHEMA_VERSION,
    SESSION_SUMMARY_SCHEMA_VERSION,
    AsrResult,
    CategoryAssessment,
    CitationCheckInput,
    CitationCheckOutput,
    CitationVerdict,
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
    SynthesizedAudio,
    TranslationInput,
    TranslationOutput,
    VoiceCastingInput,
    VoiceCastingOutput,
)

PROVIDER = "fake"
FIXTURE_PATH = Path(__file__).with_name("fixtures.json")
FAKE_PROMPT_VERSION = "fake-prompt-0"
FAKE_SCHEMA_VERSION = REPLY_ANALYSIS_SCHEMA_VERSION


@lru_cache
def load_fixtures() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    return data


class _FailureInjection:
    """Lets tests simulate typed provider failures without network access."""

    role: str

    def __init__(self, *, fail_with: ProviderErrorCode | None = None) -> None:
        self.fail_with = fail_with
        self.calls = 0

    def _enter(self) -> None:
        self.calls += 1
        if self.fail_with is not None:
            raise ProviderError(self.fail_with, role=self.role, provider=PROVIDER, message="injected")


class FakeSpeechRecognizer(_FailureInjection):
    role = "asr"

    def __init__(self, model_id: str, **kw: Any) -> None:
        super().__init__(**kw)
        self.model_id = model_id

    async def transcribe(self, audio: bytes, *, mime_type: str, language: str = "ja") -> AsrResult:
        self._enter()
        if not audio:
            raise ProviderError(
                ProviderErrorCode.INVALID_RESPONSE, role=self.role, provider=PROVIDER, message="empty audio"
            )
        fx = load_fixtures()["asr"]
        digest = hashlib.sha256(audio).hexdigest()
        return AsrResult(
            text=fx["by_sha256"].get(digest, fx["default_text"]),
            language=language,
            provider=PROVIDER,
            model_id=self.model_id,
            provider_request_id=f"fake-asr-{digest[:12]}",
            usage=ProviderUsage(input_units=len(audio), unit="requests"),
        )


class FakeConversationModel(_FailureInjection):
    """Canned replies; a speaking style uses its configured adapter name as the model ID and the
    fixture replies for that style (``"style:<id>"``), so style selection is testable offline."""

    role = "conversation"

    def __init__(self, model_id: str, style_models: dict[str, str] | None = None, **kw: Any) -> None:
        super().__init__(**kw)
        self.model_id = model_id
        self.style_models = dict(style_models or {})
        self.inputs: list[ConversationContext] = []
        # After a /do (ADR 034): what the partner says, or the wait mark.
        self.reaction = "（待つ）"

    async def stream(self, context: ConversationContext, on_delta: DeltaCallback) -> ConversationReply:
        """Hands the canned reply over in small pieces, like a token stream."""
        reply = await self.generate(context)
        for i in range(0, len(reply.text), 4):
            await on_delta(reply.text[i : i + 4])
        return reply

    async def generate(self, context: ConversationContext) -> ConversationReply:
        self._enter()
        self.inputs.append(context)
        model_id = model_for_style(
            self.style_models, self.model_id, context.speaking_style, provider=PROVIDER
        )
        fx = load_fixtures()["conversation"]
        replies: list[str] = fx.get(f"style:{context.speaking_style}") or fx.get(
            context.scenario, fx["default"]
        )
        if context.opening:
            replies = ["こんにちは。今日は何をしましたか。"]
        elif context.reacting:
            replies = [self.reaction]
        learner_turns = sum(1 for t in context.history if t.speaker == "learner")
        text = replies[learner_turns % len(replies)]
        return ConversationReply(
            text=text,
            provider=PROVIDER,
            model_id=model_id,
            prompt_version=FAKE_PROMPT_VERSION,
            usage=ProviderUsage(
                input_units=len(context.learner_text), output_units=len(text), unit="characters"
            ),
        )


class FakeAnalysisModel(_FailureInjection):
    role = "analysis"

    def __init__(self, model_id: str, **kw: Any) -> None:
        super().__init__(**kw)
        self.model_id = model_id
        self.inputs: list[ReplyAnalysisInput] = []
        self.session_inputs: list[SessionAnalysisInput] = []
        self.title_inputs: list[SessionTitleInput] = []
        self.translation_inputs: list[TranslationInput] = []
        self.suggestion_inputs: list[SuggestionInput] = []
        self.study_inputs: list[StudySuggestionInput] = []
        self.grammar_inputs: list[StudySuggestionInput] = []
        self.story_inputs: list[StoryReviewInput] = []
        self.drill_inputs: list[DrillInput] = []
        self.judge_inputs: list[JudgeInput] = []
        self.citation_inputs: list[CitationCheckInput] = []
        # (entry_id, sense_index) -> verdict for check_citations; others "supports". Tests set it.
        self.citation_verdicts: dict[tuple[str, int], str] = {}
        self.citation_fail_with: ProviderErrorCode | None = None  # fails only the citation check

    async def analyze_reply(self, context: ReplyAnalysisInput) -> ReplyAnalysisOutput:
        """Fixture keyed ``"<scenario>::<text>"`` (scenario-dependent judgements), else by text."""
        self._enter()
        self.inputs.append(context)
        fixtures = load_fixtures()["analysis"]
        fixture = fixtures.get(f"{context.scenario}::{context.text}") or fixtures.get(context.text)
        if fixture is None:
            # No fixture: abstain rather than inventing feedback.
            na = CategoryAssessment(
                status="not_assessed", rationale="Fake analyzer has no fixture for this text."
            )
            fixture_obj: dict[str, Any] = {
                k: na for k in ("grammar", "naturalness", "register", "loanword_usage")
            }
        else:
            fixture_obj = dict(fixture)
        return ReplyAnalysisOutput.model_validate(
            {
                **fixture_obj,
                "provider": PROVIDER,
                "model_id": self.model_id,
                "prompt_version": FAKE_PROMPT_VERSION,
                "schema_version": FAKE_SCHEMA_VERSION,
            }
        )

    async def analyze_session(self, context: SessionAnalysisInput) -> SessionAnalysisOutput:
        """A canned, clearly labelled summary built only from the input: it counts replies and
        cites the analyzed replies that have no correction or suggestion. Topics come from the
        fixture for the scenario (none by default). Not a language judgement."""
        self._enter()
        self.session_inputs.append(context)
        replies = [t.label for t in context.turns if t.label]
        flagged = {
            f.reply for f in context.accepted_findings if f.disposition in ("correction", "suggestion")
        }
        clear = [r for r in replies if r not in flagged and r not in context.unanalyzed_replies]
        strengths = (
            (
                SummaryPoint(
                    text="Fixture: no corrections or suggestions in these replies.",
                    replies=tuple(clear[:10]),
                ),
            )
            if clear
            else ()
        )
        topics = load_fixtures().get("session_topics", {}).get(context.scenario, [])
        return SessionAnalysisOutput(
            recap=f"Fixture summary of {len(replies)} learner repl{'y' if len(replies) == 1 else 'ies'}.",
            topics=tuple(topics),
            strengths=strengths,
            provider=PROVIDER,
            model_id=self.model_id,
            prompt_version=FAKE_PROMPT_VERSION,
            schema_version=SESSION_SUMMARY_SCHEMA_VERSION,
        )

    async def title_session(self, context: SessionTitleInput) -> SessionTitleOutput:
        """A canned, clearly labelled title: the scenario's fixture topic, or the scenario."""
        self._enter()
        self.title_inputs.append(context)
        topics = load_fixtures().get("session_topics", {}).get(context.scenario, [])
        name = topics[0] if topics else context.scenario.replace("_", " ")
        return SessionTitleOutput(
            title=f"Fixture title: {name} ({len(context.turns)} turns)",
            provider=PROVIDER,
            model_id=self.model_id,
            prompt_version=FAKE_PROMPT_VERSION,
        )

    async def translate(self, context: TranslationInput) -> TranslationOutput:
        """A clearly labelled stand-in, not a translation."""
        self._enter()
        self.translation_inputs.append(context)
        return TranslationOutput(
            text=f"Fixture translation of: {context.text}",
            provider=PROVIDER,
            model_id=self.model_id,
            prompt_version=FAKE_PROMPT_VERSION,
        )

    async def suggest(self, context: SuggestionInput) -> SuggestionOutput:
        """Clearly labelled stand-ins, not suggestions."""
        self._enter()
        self.suggestion_inputs.append(context)
        return SuggestionOutput(
            items=tuple(
                Suggestion(ja=ja, en=f"Fixture suggestion {n}")
                for n, ja in enumerate(("そうですね。", "本当ですか？", "もう一度お願いします。"), 1)
            ),
            provider=PROVIDER,
            model_id=self.model_id,
            prompt_version=FAKE_PROMPT_VERSION,
        )

    async def suggest_study(self, context: StudySuggestionInput) -> StudySuggestionOutput:
        """The fixture words that occur in the session, in fixture order; not a judgement."""
        self._enter()
        self.study_inputs.append(context)
        words = []
        for seen, word, reading, meaning in _STUDY_FIXTURE:
            line = next((t for t in context.turns if seen in t), None)
            if line is not None:
                label = line.split(" ", 1)[0]
                words.append(
                    SuggestedWord(
                        word=word, reading=reading, meaning=meaning, reason="Fixture reason.", turn=label
                    )
                )
        return StudySuggestionOutput(
            words=tuple(words), provider=PROVIDER, model_id=self.model_id, prompt_version=FAKE_PROMPT_VERSION
        )

    async def suggest_grammar(self, context: StudySuggestionInput) -> GrammarSuggestionOutput:
        """The catalogue points the detector finds in the learner's lines, in order; not a judgement."""
        from app.analysis.grammar_patterns import find_patterns
        from app.text.tokens import morphemes

        self._enter()
        self.grammar_inputs.append(context)
        points: list[SuggestedPoint] = []
        for line in context.turns:
            label, _, text = line.partition(" ")
            if not label.startswith("R"):
                continue
            for match in find_patterns(morphemes(text.partition(": ")[2])):
                if all(p.id != match.pattern.id for p in points):
                    points.append(SuggestedPoint(id=match.pattern.id, reason="Fixture reason.", turn=label))
        return GrammarSuggestionOutput(
            points=tuple(points[:4]),
            provider=PROVIDER,
            model_id=self.model_id,
            prompt_version=FAKE_PROMPT_VERSION,
        )

    async def review_story(self, context: StoryReviewInput) -> StoryReviewOutput:
        """The learner's lines joined, and one tip quoting the first; one tip with a quote that
        was never said, which the service must drop."""
        self._enter()
        self.story_inputs.append(context)
        said = [line.partition(": ")[2] for line in context.turns if line.startswith("R")]
        tips = (
            [StoryTip(kind="connecting", tip="Fixture tip.", quote=said[0][:6], better="それで、")]
            if said
            else []
        )
        tips.append(StoryTip(kind="other", tip="Fixture tip on words never said.", quote="言っていない言葉"))
        return StoryReviewOutput(
            polished="".join(said),
            tips=tuple(tips),
            provider=PROVIDER,
            model_id=self.model_id,
            prompt_version=FAKE_PROMPT_VERSION,
        )

    async def write_drill(self, context: DrillInput) -> DrillOutput:
        """The catalogue example as an exercise: its first character blanked, or the whole of it to say."""
        self._enter()
        self.drill_inputs.append(context)
        example = context.example
        if context.kind == "fill_blank":
            prompt, answers = "＿＿" + example[1:], (example[0],)
        else:
            prompt, answers = f"Fixture: say “{context.label}”.", (example,)
        return DrillOutput(
            prompt=prompt,
            answers=answers,
            translation="Fixture translation.",
            hint="Fixture hint.",
            provider=PROVIDER,
            model_id=self.model_id,
            prompt_version=FAKE_PROMPT_VERSION,
        )

    async def check_citations(self, context: CitationCheckInput) -> CitationCheckOutput:
        """``citation_verdicts`` for a cited sense, else ``supports``. Not a language judgement."""
        self._enter()
        self.citation_inputs.append(context)
        if self.citation_fail_with is not None:
            raise ProviderError(
                self.citation_fail_with, role=self.role, provider=PROVIDER, message="injected"
            )
        return CitationCheckOutput(
            verdicts=tuple(
                CitationVerdict(
                    key=c.key,
                    verdict=self.citation_verdicts.get((c.entry_id, c.sense_index), "supports"),
                )
                for c in context.claims
            ),
            provider=PROVIDER,
            model_id=self.model_id,
            prompt_version=FAKE_PROMPT_VERSION,
        )

    async def judge_drill(self, context: JudgeInput) -> JudgeOutput:
        """``correct`` for a model answer being checked (no answers given) or one that contains 正
        or is a model answer; ``unsure`` if it contains ？; else ``incorrect``."""
        self._enter()
        self.judge_inputs.append(context)
        verdict = (
            "correct"
            if not context.answers
            or "正" in context.learner_answer
            or context.learner_answer in context.answers
            else "unsure"
            if "？" in context.learner_answer
            else "incorrect"
        )
        return JudgeOutput(
            verdict=verdict,
            uses_point=verdict == "correct",
            explanation="Fixture verdict.",
            corrected=context.answers[0] if context.answers else context.learner_answer,
            provider=PROVIDER,
            model_id=self.model_id,
            prompt_version=FAKE_PROMPT_VERSION,
        )


_STUDY_FIXTURE = (  # (as written in a session, dictionary form, reading, meaning)
    ("マンション", "マンション", "まんしょん", "apartment building"),
    ("アプリ", "アプリ", "あぷり", "app"),
    ("食べ", "食べる", "たべる", "to eat"),
    ("箸", "箸", "はし", "chopsticks"),
)


class FakeSpeechSynthesizer(_FailureInjection):
    """Returns a deterministic, playable silent WAV whose length scales with the text."""

    role = "tts"
    SAMPLE_RATE = 16_000

    def __init__(self, model_id: str, **kw: Any) -> None:
        super().__init__(**kw)
        self.model_id = model_id

    async def synthesize(self, text: str, *, voice: str) -> SynthesizedAudio:
        self._enter()
        seconds = min(max(len(text) * 0.1, 0.3), 5.0)
        frames = int(self.SAMPLE_RATE * seconds)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.SAMPLE_RATE)
            w.writeframes(b"\x00\x00" * frames)
        return SynthesizedAudio(
            audio=buf.getvalue(),
            mime_type="audio/wav",
            provider=PROVIDER,
            model_id=self.model_id,
            voice=voice,
            voice_label="fake voice (silent mock)",
            credit="fake TTS (mock)",
            usage=ProviderUsage(input_units=len(text), unit="characters"),
        )


FAKE_VOICES = tuple(
    Voice(id=id, name=f"Fake {gender}", description="Silent mock", gender=gender, age="adult", credit="fake")
    for id, gender in (("fake-voice-ja", "female"), ("fake-voice-ja-2", "male"))
)


class FakeDictionaryProvider:
    """Fixture dictionary. Provenance is explicitly marked ``is_fixture`` / NOT JMdict."""

    def __init__(self) -> None:
        fx = load_fixtures()["dictionary"]
        self._provenance = DictionaryProvenance.model_validate(fx["provenance"])
        self._entries = [DictionaryEntry.model_validate(e) for e in fx["entries"]]

    @staticmethod
    def _candidate(entry: DictionaryEntry, match_type: str) -> DictionaryCandidate:
        return DictionaryCandidate.model_validate(
            {
                "entry_id": entry.entry_id,
                "writing": entry.writings[0] if entry.writings else None,
                "reading": entry.readings[0],
                "senses": entry.senses,
                "match_type": match_type,
            }
        )

    def lookup(
        self,
        *,
        surface: str,
        lemma: str | None = None,
        reading: str | None = None,
        context: str | None = None,
    ) -> list[DictionaryCandidate]:
        out: list[DictionaryCandidate] = []
        seen: set[str] = set()
        probes = [(surface, "surface"), (lemma, "lemma")]
        for value, match_type in probes:
            for e in self._entries:
                if value and value in e.writings and e.entry_id not in seen:
                    out.append(self._candidate(e, match_type))
                    seen.add(e.entry_id)
        for value in (reading, surface):
            for e in self._entries:
                if value and value in e.readings and e.entry_id not in seen:
                    out.append(self._candidate(e, "reading"))
                    seen.add(e.entry_id)
        return out

    def search(self, query: str, *, language: str, limit: int = 20) -> list[DictionaryCandidate]:
        q = query.strip().lower()
        if not q:
            return []
        out: list[DictionaryCandidate] = []
        for e in self._entries:
            if language == "en":
                if any(q in g.lower() for s in e.senses for g in s.glosses):
                    out.append(self._candidate(e, "english"))
            elif any(q in w for w in e.writings):
                out.append(self._candidate(e, "surface"))
            elif any(q in r for r in e.readings):
                out.append(self._candidate(e, "reading"))
        return out[:limit]

    def get_entry(self, entry_id: str) -> DictionaryEntry | None:
        return next((e for e in self._entries if e.entry_id == entry_id), None)

    def get_version(self) -> DictionaryProvenance:
        return self._provenance


class InMemoryAudioStore:
    """Test double for ``AudioStore``. Keys are random and never derived from user input."""

    def __init__(self) -> None:
        self._objects: dict[str, tuple[bytes, str]] = {}

    async def put(self, owner_id: str, turn_id: str, blob: bytes, mime_type: str) -> str:
        key = f"audio/{secrets.token_hex(16)}"
        self._objects[key] = (blob, mime_type)
        return key

    async def read(self, object_key: str) -> tuple[bytes, str]:
        try:
            return self._objects[object_key]
        except KeyError:
            raise FileNotFoundError(object_key) from None

    async def delete(self, object_key: str) -> None:
        self._objects.pop(object_key, None)


__all__ = [
    "FakeAnalysisModel",
    "FakeConversationModel",
    "FakeDictionaryProvider",
    "FakeSpeechRecognizer",
    "FakeSpeechSynthesizer",
    "InMemoryAudioStore",
]


FAKE_SCENE_PROMPT_VERSION = "fake-scene-manager-0"
FAKE_OBJECTIVES_PROMPT_VERSION = "fake-objectives-0"
_GOODBYES = ("ごちそうさま", "さようなら", "また来ます", "失礼します", "今日はここまで")


class FakeSceneManager(_FailureInjection):
    """Deterministic scene manager for tests and demos without a model (ADR 009). Fixed rules on
    the latest learner turn: menu item names are orders of one, お会計 moves to paying, a few
    goodbye phrases end the conversation, …に着きました moves both
    characters and …に行きましょう suggests a move. ``scripted``
    replaces the rules with fixed calls. ``narration`` is the line it narrates when asked
    (default: nothing happens). Not a language judgement."""

    role = "scene_manager"

    def __init__(
        self,
        model_id: str,
        *,
        scripted: list[ToolCall] | None = None,
        narration: ToolCall | None = None,
        action: ToolCall | None = None,
        direction: ToolCall | None = None,
        feeling: str = "neutral",
        **kw: Any,
    ) -> None:
        super().__init__(**kw)
        self.model_id = model_id
        self.feeling = feeling
        self.feeling_inputs: list[SceneManagerInput] = []
        self.scripted = scripted
        self.narration = narration
        self.action = action
        self.direction = direction
        self.narration_inputs: list[SceneManagerInput] = []
        self.locate_inputs: list[SceneManagerInput] = []
        self.direction_inputs: list[SceneManagerInput] = []
        self.action_inputs: list[SceneManagerInput] = []
        self.move_inputs: list[SceneManagerInput] = []
        self.inputs: list[SceneManagerInput] = []
        self.objective_inputs: list[ObjectivesInput] = []
        self.casting_inputs: list[VoiceCastingInput] = []

    async def feel(self, context: SceneManagerInput) -> FeelingOutput:
        """Always ``self.feeling`` (default neutral); not a judgement."""
        self._enter()
        self.feeling_inputs.append(context)
        return FeelingOutput(
            feeling=self.feeling, provider="fake", model_id=self.model_id, prompt_version="fake-feeling"
        )

    async def cast_voice(self, context: VoiceCastingInput) -> VoiceCastingOutput:
        """Always the last voice; not a judgement."""
        self._enter()
        self.casting_inputs.append(context)
        return VoiceCastingOutput(
            voice=context.voices[-1].id,
            provider=PROVIDER,
            model_id=self.model_id,
            prompt_version="fake-voice-casting-1",
        )

    async def generate_objectives(self, context: ObjectivesInput) -> ObjectivesOutput:
        """The scenario's first three template objectives (ADR 011); fixtures, not generated."""
        self._enter()
        self.objective_inputs.append(context)
        pool = TEMPLATES.get(context.scenario) or TEMPLATES["free_conversation"]
        return ObjectivesOutput(
            texts=tuple(p[1 if context.language == "ja" else 0] for p in pool[:3]),
            provider=PROVIDER,
            model_id=self.model_id,
            prompt_version=FAKE_OBJECTIVES_PROMPT_VERSION,
        )

    async def manage(self, context: SceneManagerInput) -> SceneManagerOutput:
        self._enter()
        if context.narration:
            self.narration_inputs.append(context)
            calls = [self.narration or ToolCall("nothing_happens", {})]
        elif context.direction:
            self.direction_inputs.append(context)
            if context.acting and self.direction is None:
                # The server's coin, so tests can see the result comes from its draw (ADR 034).
                side = "表" if str((context.chance or {}).get("coin", "")).startswith("表") else "裏"
                en = "heads" if side == "表" else "tails"
                calls = [
                    ToolCall(
                        "narrate",
                        {"text": f"コインを投げると、{side}が出ました。", "en": f"You toss a coin: {en}."},
                    )
                ]
            else:
                calls = [
                    self.direction
                    or ToolCall("narrate", {"text": "雪が降り始めました。", "en": "It starts to snow."})
                ]
        elif context.action:
            self.action_inputs.append(context)
            calls = [self.action or ToolCall("no_action", {})]
        elif context.moves:
            self.move_inputs.append(context)
            calls = self._moves(context)
        elif context.locate:
            self.locate_inputs.append(context)
            ja, en = "テストの場所", "A test place"
            place = {"learner_ja": ja, "learner_en": en, "partner_ja": ja, "partner_en": en}
            calls = [ToolCall("set_places", place)]
        else:
            self.inputs.append(context)
            calls = list(self.scripted) if self.scripted is not None else self._rules(context)
        return SceneManagerOutput(
            calls=tuple(calls or [ToolCall("continue_conversation", {})]),
            provider=PROVIDER,
            model_id=self.model_id,
            prompt_version=FAKE_SCENE_PROMPT_VERSION,
        )

    @staticmethod
    def _moves(context: SceneManagerInput) -> list[ToolCall]:
        """Fixture rules: the words before に着きました or に行きましょう are the place."""
        said = next((t.text for t in reversed(context.turns) if t.speaker == "learner"), "")
        for words, how in (("に着きました", "already_there"), ("に行きましょう", "agreed_to_go")):
            if words in said:
                place = {"place_ja": said.split(words)[0], "place_en": "A new place"}
                return [ToolCall("set_setting", {"how": how, "who": "both", **place})]
        return [ToolCall("nobody_moves", {})]

    @staticmethod
    def _rules(context: SceneManagerInput) -> list[ToolCall]:
        said = next((t.text for t in reversed(context.turns) if t.speaker == "learner"), "")
        calls: list[ToolCall] = []
        scene = context.state.restaurant
        if scene is not None:
            calls += [
                ToolCall("add_to_order", {"item_id": i.id, "quantity": 1})
                for i in scene.menu
                if i.name in said
            ]
            if calls and scene.stage == "seated":
                calls.append(ToolCall("set_stage", {"stage": "ordering"}))
            if "お会計" in said:
                calls.append(ToolCall("set_stage", {"stage": "paying"}))
        if any(g in said for g in _GOODBYES):
            calls.append(ToolCall("end_conversation", {"reason": "goodbye"}))
        met = context.state.met_ids()
        calls += [  # a fixture rule: the learner says "objective N" (目標N) to complete it
            ToolCall("complete_objective", {"objective_id": o.id})
            for n, o in enumerate(context.objectives, start=1)
            if o.id not in met and f"目標{n}" in said
        ]
        return calls
