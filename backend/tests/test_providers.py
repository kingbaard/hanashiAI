"""Mock-provider contract tests (M0 exit test: "mock provider tests pass")."""

import io
import wave
from pathlib import Path

import pytest

from app.core.settings import Settings
from app.providers import protocols
from app.providers.embeddings import FakeEmbeddingModel
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.fake import (
    FakeAnalysisModel,
    FakeConversationModel,
    FakeDictionaryProvider,
    FakeSpeechRecognizer,
    FakeSpeechSynthesizer,
    InMemoryAudioStore,
)
from app.providers.registry import build_providers
from app.providers.types import (
    CategoryAssessment,
    ConversationContext,
    ConversationTurn,
    FeedbackItem,
    ReplyAnalysisInput,
    ReplyAnalysisOutput,
    validate_spans,
)
from tests.conftest import make_settings

MOVIE_AUDIO = b"fake-audio:yesterday-movie"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(tmp_path)


def test_fakes_satisfy_protocols(settings: Settings) -> None:
    p = build_providers(settings)
    assert isinstance(p.asr, protocols.SpeechRecognizer)
    assert isinstance(p.conversation, protocols.ConversationModel)
    assert isinstance(p.analysis, protocols.AnalysisModel)
    assert isinstance(p.tts, protocols.SpeechSynthesizer)
    assert isinstance(p.dictionary, protocols.DictionaryProvider)
    assert isinstance(InMemoryAudioStore(), protocols.AudioStore)
    assert isinstance(FakeEmbeddingModel(), protocols.EmbeddingModel)


def test_unknown_provider_is_typed_configuration_error(tmp_path: Path) -> None:
    with pytest.raises(ProviderError) as exc:
        build_providers(make_settings(tmp_path, analysis_provider="not-a-provider"))
    assert exc.value.code is ProviderErrorCode.CONFIGURATION_ERROR
    assert exc.value.role == "analysis"
    assert not exc.value.retryable


def test_changing_analysis_model_does_not_change_conversation(tmp_path: Path) -> None:
    a = build_providers(make_settings(tmp_path, analysis_model="analysis-A"))
    b = build_providers(make_settings(tmp_path, analysis_model="analysis-B"))
    assert a.analysis_config.model_id != b.analysis_config.model_id
    assert a.conversation_config == b.conversation_config


async def test_asr_is_deterministic_and_reports_model() -> None:
    asr = FakeSpeechRecognizer("asr-x")
    r1 = await asr.transcribe(MOVIE_AUDIO, mime_type="audio/webm")
    r2 = await asr.transcribe(MOVIE_AUDIO, mime_type="audio/webm")
    assert r1 == r2
    assert r1.text == "昨日、友達に映画を見ました。"
    assert (r1.provider, r1.model_id) == ("fake", "asr-x")
    default = await asr.transcribe(b"anything-else", mime_type="audio/webm")
    assert default.text == "こんにちは。"


async def test_asr_rejects_empty_audio() -> None:
    with pytest.raises(ProviderError) as exc:
        await FakeSpeechRecognizer("m").transcribe(b"", mime_type="audio/webm")
    assert exc.value.code is ProviderErrorCode.INVALID_RESPONSE


@pytest.mark.parametrize("code", list(ProviderErrorCode))
async def test_failure_injection_raises_typed_errors(code: ProviderErrorCode) -> None:
    model = FakeAnalysisModel("m", fail_with=code)
    ctx = ReplyAnalysisInput(turn_id="t", revision_no=1, text="x", scenario="s", target_register="polite")
    with pytest.raises(ProviderError) as exc:
        await model.analyze_reply(ctx)
    assert exc.value.code is code
    assert exc.value.retryable == (code in {"rate_limited", "timeout", "unavailable"})


async def test_conversation_failure_independent_of_analysis_failure() -> None:
    """Analyzer outage must not affect the conversation adapter (FR-113 groundwork)."""
    analysis = FakeAnalysisModel("a", fail_with=ProviderErrorCode.TIMEOUT)
    conv = FakeConversationModel("c")
    ctx = ConversationContext(
        scenario="restaurant",
        target_register="polite",
        skill_level="beginner",
        learner_text="コーヒーをください。",
        learner_text_source="asr",
    )
    reply = await conv.generate(ctx)
    assert reply.text == "いらっしゃいませ。ご注文はお決まりですか。"
    assert analysis.calls == 0


async def test_conversation_is_deterministic_per_history() -> None:
    conv = FakeConversationModel("c")
    history = (ConversationTurn(speaker="learner", text="a"), ConversationTurn(speaker="assistant", text="b"))
    ctx = ConversationContext(
        scenario="unknown-scenario",
        target_register="casual",
        skill_level="beginner",
        history=history,
        learner_text="c",
        learner_text_source="confirmed",
    )
    assert (await conv.generate(ctx)).text == "いいですね。それからどうしましたか。"


async def test_analysis_fixture_spans_match_text() -> None:
    text = "昨日、友達に映画を見ました。"
    out = await FakeAnalysisModel("a").analyze_reply(
        ReplyAnalysisInput(turn_id="t", revision_no=1, text=text, scenario="s", target_register="polite")
    )
    validate_spans(out, text)
    [item] = out.grammar.items
    assert (item.original_text, item.suggestion, item.disposition) == ("に", "と", "correction")
    assert out.model_dump()["register"]["status"] == "ok"


async def test_analysis_accepts_established_loanword_fixture() -> None:
    text = "マンションに住んでいます。"
    out = await FakeAnalysisModel("a").analyze_reply(
        ReplyAnalysisInput(turn_id="t", revision_no=1, text=text, scenario="s", target_register="polite")
    )
    validate_spans(out, text)
    assert not [i for i in out.all_items() if i.disposition == "correction"]
    [item] = out.loanword_usage.items
    assert item.usage_status == "appropriate"
    assert item.lexical_kind == "established_loanword"


async def test_analysis_without_fixture_abstains() -> None:
    out = await FakeAnalysisModel("a").analyze_reply(
        ReplyAnalysisInput(
            turn_id="t", revision_no=1, text="未知の文。", scenario="s", target_register="polite"
        )
    )
    assert out.all_items() == ()
    assert out.grammar.status == "not_assessed"


def test_validate_spans_uses_code_points_for_non_bmp() -> None:
    text = "𠮷野家に行きました"  # 𠮷 is outside the BMP (2 UTF-16 units, 1 code point)
    item = FeedbackItem(
        id="i",
        category="grammar",
        disposition="uncertain",
        verification_state="abstained",
        start_cp=3,
        end_cp=4,
        original_text="に",
        explanation="x",
    )
    na = CategoryAssessment(status="ok", rationale="")
    out = ReplyAnalysisOutput(
        grammar=CategoryAssessment(status="uncertain", rationale="", items=(item,)),
        naturalness=na,
        register_=na,
        loanword_usage=na,
        provider="p",
        model_id="m",
        prompt_version="v",
        schema_version="s",
    )
    validate_spans(out, text)
    with pytest.raises(ValueError, match="does not match"):
        validate_spans(out, "x" + text)


def test_feedback_item_rejects_inverted_span() -> None:
    with pytest.raises(ValueError):
        FeedbackItem(
            id="i",
            category="grammar",
            disposition="correction",
            verification_state="accepted",
            start_cp=4,
            end_cp=2,
            original_text="",
            explanation="",
        )


async def test_tts_returns_playable_wav() -> None:
    audio = await FakeSpeechSynthesizer("tts").synthesize("こんにちは", voice="v1")
    assert audio.mime_type == "audio/wav"
    assert audio.voice == "v1"
    with wave.open(io.BytesIO(audio.audio)) as w:
        assert w.getnchannels() == 1
        assert w.getnframes() > 0
    assert audio == await FakeSpeechSynthesizer("tts").synthesize("こんにちは", voice="v1")


def test_dictionary_fixture_is_labelled_not_jmdict() -> None:
    prov = FakeDictionaryProvider().get_version()
    assert prov.is_fixture
    assert "NOT JMdict" in prov.name


def test_dictionary_lookup_lemma_and_ambiguous_reading() -> None:
    d = FakeDictionaryProvider()
    [c] = d.lookup(surface="食べました", lemma="食べる")
    assert (c.writing, c.match_type) == ("食べる", "lemma")
    hashi = d.lookup(surface="はし")
    assert {c.writing for c in hashi} == {"橋", "箸", "端"}  # ambiguity is surfaced, not resolved
    assert d.lookup(surface="存在しない語") == []


def test_dictionary_search_and_get_entry() -> None:
    d = FakeDictionaryProvider()
    assert [c.entry_id for c in d.search("chopsticks", language="en")] == ["fixture:hashi-chopsticks"]
    assert d.search("マンション", language="ja")[0].match_type == "reading"
    assert d.search("", language="ja") == []
    assert d.get_entry("fixture:taberu") is not None
    assert d.get_entry("missing") is None


async def test_in_memory_audio_store_roundtrip() -> None:
    store = InMemoryAudioStore()
    key = await store.put("owner", "turn", b"abc", "audio/webm")
    assert "owner" not in key and "turn" not in key
    assert await store.read(key) == (b"abc", "audio/webm")
    await store.delete(key)
    with pytest.raises(FileNotFoundError):
        await store.read(key)
