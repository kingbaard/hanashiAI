"""Provider-neutral data contracts exchanged with adapters.

These are schema-validated with Pydantic so that every adapter (fake or real)
is held to the same structure. Offsets are Unicode code points, half-open
``[start_cp, end_cp)`` into the exact analyzed text (TDD §4.2).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.objectives import Objective
from app.domain.personas import Persona
from app.domain.scenes import RestaurantScene, SceneState, ToolCall
from app.domain.setup import SessionSetup
from app.domain.voices import Voice


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ProviderUsage(_Frozen):
    """Usage units reported by a provider, when available (FR-116)."""

    input_units: int | None = None
    output_units: int | None = None
    unit: Literal["tokens", "characters", "seconds", "requests"] | None = None


# ----------------------------------------------------------------- ASR / TTS


class AsrResult(_Frozen):
    text: str
    language: str
    provider: str
    model_id: str
    provider_request_id: str | None = None
    # Free-text note only; this is NOT a calibrated confidence value.
    uncertainty_note: str | None = None
    usage: ProviderUsage | None = None


class SynthesizedAudio(_Frozen):
    audio: bytes
    mime_type: str
    provider: str
    model_id: str
    voice: str
    # Human-readable voice name and the attribution the voice's terms require (shown in the UI).
    voice_label: str | None = None
    credit: str | None = None
    usage: ProviderUsage | None = None


# ------------------------------------------------------------- conversation

Register = Literal["casual", "polite", "formal"]


class ConversationTurn(_Frozen):
    speaker: Literal["learner", "assistant"]
    text: str
    # Assistant: the learner spoke over this reply; ``text`` is only the part they heard.
    interrupted: bool = False
    # Assistant: what the scene manager narrated right after this reply (ADR 014).
    narration: str | None = None
    # ``narration`` is what the partner did while saying it (ADR 024).
    by_partner: bool = False
    # Assistant, two partners (ADR 049): said by the second partner; ``to_learner``: said to the
    # learner (a reply, an opening, a reaction to what they did), not to the other partner. False
    # when unknown: a partner answering the other may speak to either.
    by_second: bool = False
    to_learner: bool = False


class GrammarGoalHint(_Frozen):
    """A grammar point the learner wants to use and has not yet (ADR 035)."""

    label: str
    label_ja: str
    example: str


class ConversationContext(_Frozen):
    scenario: str
    target_register: Register
    skill_level: str
    history: tuple[ConversationTurn, ...] = ()
    learner_text: str
    # The partner speaks first (ADR 018): no learner text, and no history.
    opening: bool = False
    # Distinguishes confirmed learner text from unconfirmed ASR (TDD §5.3).
    learner_text_source: Literal["asr", "confirmed"]
    # Speaking style of the partner (ADR 007); selects the adapter model.
    speaking_style: str = "standard"
    # The scene as last recorded by the scene manager (ADR 009); None without one.
    scene: SceneState | None = None
    # Who the partner is (ADR 012); None gives the generic role only.
    persona: Persona | None = None
    # What the learner asked for (ADR 017).
    setup: SessionSetup | None = None
    # Group scene (ADR 027): the other person there. Each speaks in turns of their own (ADR 049):
    # ``persona`` is the one speaking now, ``companion`` the other; ``as_second`` when the one
    # speaking is the second partner, not the session's partner.
    companion: Persona | None = None
    as_second: bool = False
    # Two partners (ADR 049): answering the other partner's line just before, or saying nothing;
    # ``chime_to_learner``: that line was said to the learner.
    chime: bool = False
    chime_to_learner: bool = False
    # Something said anywhere in the session, also before ``history``, suggests that someone is
    # under 18 (ADR 021).
    minor_possible: bool = False
    # The deployment allows sexual subjects (``ADULT_CONTENT``, ADR 047); off unless a caller says so.
    adult_content: bool = False
    # Grammar points the learner wants to use and has not yet (ADR 035).
    grammar_goals: tuple[GrammarGoalHint, ...] = ()
    # After the learner's /do (ADR 034): no learner text; the partner may react or wait.
    reacting: bool = False
    poked: bool = False  # reacting to what the partner did on the learner's /poke (ADR 037)
    thinking: bool = False  # the learner chose a slower partner that thinks first (ADR 038)
    responded: bool = False  # reacting after acting on the learner's /do themselves (ADR 039)
    # Memory (ADR 041). ``history_from``: sequence number of the oldest turn in ``history`` when
    # older ones were left out (None: nothing was). ``recalled``: earlier exchanges of this
    # session; ``remembered``: what the learner said in earlier sessions. Quoted in the prompt.
    history_from: int | None = None
    recalled: tuple[str, ...] = ()
    remembered: tuple[str, ...] = ()
    # With ``responded``: what the learner did and what the partner did about it, said plainly,
    # since the scene lines have no subject.
    learner_did: str | None = None
    partner_did: str | None = None


class ConversationReply(_Frozen):
    text: str
    provider: str
    model_id: str
    prompt_version: str | None = None
    provider_request_id: str | None = None
    usage: ProviderUsage | None = None


# ----------------------------------------------------------------- analysis

Category = Literal["grammar", "naturalness", "register", "loanword_usage", "responsiveness"]
Disposition = Literal["correct", "correction", "suggestion", "uncertain"]
VerificationState = Literal["accepted", "abstained", "disputed"]
LexicalKind = Literal["established_loanword", "wasei_eigo", "false_friend", "code_switch", "other"]
LexicalUsageStatus = Literal["appropriate", "context_limited", "meaning_mismatch", "uncertain"]
CATEGORIES: tuple[Category, ...] = ("grammar", "naturalness", "register", "loanword_usage", "responsiveness")
# Version of the reply-analysis output contract (TDD §6.1); stored with every run.
REPLY_ANALYSIS_SCHEMA_VERSION = "reply-analysis-1"


class DictionaryRef(_Frozen):
    """Only populated when a dictionary lookup actually supported the claim."""

    entry_id: str
    sense_index: int = Field(ge=1)
    dataset_version: str


class FeedbackItem(_Frozen):
    id: str
    category: Category
    disposition: Disposition
    verification_state: VerificationState
    start_cp: int | None = Field(default=None, ge=0)
    end_cp: int | None = Field(default=None, ge=0)
    original_text: str
    suggestion: str | None = None
    explanation: str
    lexical_kind: LexicalKind | None = None
    usage_status: LexicalUsageStatus | None = None
    dictionary_refs: tuple[DictionaryRef, ...] = ()
    # Responsiveness items only (ADR 008): the partner's question or offer the reply did not
    # answer, quoted from the partner's previous turn as the learner heard it (checked by
    # verification).
    partner_question: str | None = None
    # Set by server-side verification (app.analysis.verify), never by the model: why the item
    # was withheld or changed. Shown to the learner when they open withheld points.
    verification_note: str | None = None

    @model_validator(mode="after")
    def _check_span(self) -> FeedbackItem:
        if (self.start_cp is None) != (self.end_cp is None):
            raise ValueError("start_cp and end_cp must both be set or both be null")
        if self.start_cp is not None and self.end_cp is not None and self.start_cp >= self.end_cp:
            raise ValueError("start_cp must be < end_cp")
        return self


class CategoryAssessment(_Frozen):
    status: Literal["ok", "issues_found", "uncertain", "not_assessed"]
    rationale: str
    items: tuple[FeedbackItem, ...] = ()


class LexicalCandidate(_Frozen):
    """A katakana or Latin-script word in the learner's text, with what the dictionary actually
    returned for it (M6, TDD §6.2). Found by the tokenizer, not by the model; it marks words to
    check, not words that are wrong. ``entries`` is empty when the dictionary has no entry,
    which is not evidence of an error (FR-067)."""

    start_cp: int = Field(ge=0)
    end_cp: int = Field(ge=1)
    surface: str
    lemma: str
    reading: str
    entries: tuple[DictionaryCandidate, ...] = ()


class ReplyAnalysisInput(_Frozen):
    turn_id: str
    revision_no: int = Field(ge=1)
    text: str
    scenario: str
    target_register: Register
    nearby_turns: tuple[ConversationTurn, ...] = ()
    lexical_candidates: tuple[LexicalCandidate, ...] = ()
    # Release of the dictionary the candidates came from; references must name it.
    dictionary_version: str | None = None
    explanation_language: Literal["en", "ja"] = "en"
    # Session speaking style (ADR 007): forms that fit it are not errors.
    speaking_style: str = "standard"
    # The situation as the learner described it before the session (ADR 017).
    situation: str | None = None
    # Who the learner said they are (ADR 026): what they say about themselves is not checked.
    learner: str | None = None


class ReplyAnalysisOutput(_Frozen):
    # "register" is exposed under that name (TDD §6.1) but stored as ``register_``
    # because BaseModel already defines a ``register`` attribute.
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True, serialize_by_alias=True)

    grammar: CategoryAssessment
    naturalness: CategoryAssessment
    register_: CategoryAssessment = Field(alias="register")
    loanword_usage: CategoryAssessment
    # ADR 008. Defaults to not assessed for analyzers and stored runs from before the check.
    responsiveness: CategoryAssessment = Field(
        default_factory=lambda: CategoryAssessment(status="not_assessed", rationale="Not checked.")
    )
    provider: str
    model_id: str
    prompt_version: str
    schema_version: str
    usage: ProviderUsage | None = None

    def all_items(self) -> tuple[FeedbackItem, ...]:
        return (
            self.grammar.items
            + self.naturalness.items
            + self.register_.items
            + self.loanword_usage.items
            + self.responsiveness.items
        )


def validate_spans(output: ReplyAnalysisOutput, text: str) -> None:
    """Reject items whose code-point span does not quote the analyzed text exactly."""
    codepoints = list(text)  # Python str indexing is by code point.
    for item in output.all_items():
        if item.start_cp is None or item.end_cp is None:
            continue
        if item.end_cp > len(codepoints):
            raise ValueError(f"feedback {item.id}: span exceeds text length")
        if "".join(codepoints[item.start_cp : item.end_cp]) != item.original_text:
            raise ValueError(f"feedback {item.id}: original_text does not match span")


# Version of the session-summary output contract (TDD §6.3); stored with every summary run.
SESSION_SUMMARY_SCHEMA_VERSION = "session-summary-1"


class SummaryTurn(_Frozen):
    """One turn of the conversation as the summarizer sees it. Learner replies are labelled
    ``R1``, ``R2`` … in order; the model cites these labels, never database IDs."""

    speaker: Literal["learner", "assistant"]
    text: str
    label: str | None = None  # learner replies only
    interrupted: bool = False


class SummaryFinding(_Frozen):
    """An accepted finding of a reply's current analysis, as given to the summarizer."""

    reply: str  # the reply label, e.g. "R2"
    category: Category
    disposition: Disposition
    original_text: str
    suggestion: str | None = None
    partner_question: str | None = None  # responsiveness findings (ADR 008)


class SessionAnalysisInput(_Frozen):
    session_id: str
    scenario: str
    target_register: Register
    turns: tuple[SummaryTurn, ...]
    accepted_findings: tuple[SummaryFinding, ...] = ()
    # Replies whose current text has no completed analysis (pending or failed).
    unanalyzed_replies: tuple[str, ...] = ()
    explanation_language: Literal["en", "ja"] = "en"
    speaking_style: str = "standard"
    # What was left out to fit the model's window (``session_summary.fit_input``), for the model to
    # know it is not seeing everything; None if nothing was.
    omitted: str | None = None


class SummaryPoint(_Frozen):
    text: str = Field(min_length=1, max_length=400)
    replies: tuple[str, ...] = Field(default=(), max_length=10)


class SessionAnalysisOutput(_Frozen):
    """What a conversation summary may contain (FR-040, FR-041, FR-043). Counts and practice
    priorities are not here: the server computes them from verified findings."""

    recap: str = Field(min_length=1, max_length=1200)
    topics: tuple[str, ...] = Field(default=(), max_length=8)
    strengths: tuple[SummaryPoint, ...] = Field(default=(), max_length=5)
    provider: str
    model_id: str
    prompt_version: str
    schema_version: str
    usage: ProviderUsage | None = None


# --------------------------------------------------------------- dictionary


class DictionarySense(_Frozen):
    sense_index: int = Field(ge=1)
    glosses: tuple[str, ...]
    part_of_speech: tuple[str, ...] = ()
    usage_tags: tuple[str, ...] = ()


class DictionaryProvenance(_Frozen):
    name: str
    dataset_version: str
    license_name: str
    license_url: str
    attribution: str
    # True for the deterministic test fixture; never presented as JMdict data.
    is_fixture: bool
    upstream_url: str | None = None
    source_sha256: str | None = Field(default=None, description="SHA-256 of the imported source file.")


class DictionaryCandidate(_Frozen):
    entry_id: str
    writing: str | None
    reading: str
    senses: tuple[DictionarySense, ...]
    match_type: Literal["surface", "lemma", "reading", "english"]


class DictionaryEntry(_Frozen):
    entry_id: str
    writings: tuple[str, ...]
    readings: tuple[str, ...]
    senses: tuple[DictionarySense, ...]


# Defined before the dictionary types they refer to.
LexicalCandidate.model_rebuild()
ReplyAnalysisInput.model_rebuild()


class TitleTurn(_Frozen):
    """One turn as the title generator sees it."""

    speaker: Literal["learner", "assistant"]
    text: str


class SessionTitleInput(_Frozen):
    """The conversation so far, for a short session-list title."""

    session_id: str
    scenario: str
    turns: tuple[TitleTurn, ...]
    language: Literal["en", "ja"] = "en"


class SessionTitleOutput(_Frozen):
    title: str
    provider: str
    model_id: str
    prompt_version: str | None = None
    usage: ProviderUsage | None = None


class TranslationInput(_Frozen):
    """One AI reply to translate into English (ADR 028), with the lines before it as context."""

    text: str
    before: tuple[str, ...] = ()


class SuggestionInput(_Frozen):
    """What the learner could say next (/suggest), or ways to say ``want_to_say`` (/say); ADR 029."""

    scenario: str
    target_register: str
    skill_level: str = "beginner"
    turns: tuple[str, ...] = ()  # "Learner: …" / "Partner: …", oldest first
    partner: str | None = None  # name and who they are, so a line can use the name
    situation: str | None = None
    want_to_say: str | None = None


class Suggestion(_Frozen):
    ja: str
    en: str


class SuggestionOutput(_Frozen):
    items: tuple[Suggestion, ...]
    provider: str
    model_id: str
    prompt_version: str | None = None
    usage: ProviderUsage | None = None


class TranslationOutput(_Frozen):
    text: str
    provider: str
    model_id: str
    prompt_version: str | None = None
    usage: ProviderUsage | None = None


# ----------------------------------------------------------------- scene manager (ADR 009)


class SceneManagerInput(_Frozen):
    """One exchange to record: the turns end with the AI reply the learner just heard."""

    session_id: str
    scenario: str
    target_register: Register
    state: SceneState
    tools: tuple[dict[str, object], ...]
    turns: tuple[ConversationTurn, ...]
    objectives: tuple[Objective, ...] = ()  # ADR 011; met ones are in ``state.objectives_met``
    skill_level: str = "beginner"
    situation: str | None = None  # as the learner described it (ADR 017)
    partner: str | None = None  # who the partner plays, for what they do (ADR 024)
    narration: bool = False  # asks for something to happen instead of for a record (ADR 014)
    action: bool = False  # asks what the partner does while saying the reply (ADR 024)
    direction: str | None = None  # the learner's /scene wish (ADR 029), or with ``acting`` their /do
    acting: bool = (
        False  # ``direction`` is what the learner does; the manager says how it turns out (ADR 034)
    )
    chance: dict[str, str | int] | None = (
        None  # with ``acting`` or ``action``: the server's fair draws (ADR 034)
    )
    refused: str | None = None  # with ``acting`` or ``action``: why the previous outcome was not accepted
    poked: bool = False  # with ``action``: the learner's /poke, so the partner must do something (ADR 037)
    responding: bool = False  # with ``action``: what the partner does about the learner's /do (ADR 039)
    # with ``action``: sexual actions allowed (ADR 047): set by the server only for the close-friend
    # style when nothing in the session suggests anyone is under 18; never from the model or learner
    adult: bool = False
    # A group scene (ADR 048): the second partner, as ``partner`` is described; and with ``poked``,
    # which of the two the learner asked to do something (None: whoever fits).
    companion: str | None = None
    target: Literal["partner", "second"] | None = None
    idea: str | None = None  # with ``narration``: what happens, for the manager to fit and phrase
    ideas: tuple[str, ...] = ()  # with ``narration``: suggestions it may use, adapt or pass over
    moves: bool = False  # asks only about where the characters are (ADR 022, 023)
    locate: bool = False  # asks where the learner's own scene starts; no turns yet (ADR 022)


class SceneManagerOutput(_Frozen):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    calls: tuple[ToolCall, ...]
    provider: str
    model_id: str
    prompt_version: str
    usage: ProviderUsage | None = None


class StudySuggestionInput(_Frozen):
    """A finished session, for words to study (ADR 032). ``turns`` are labelled "R1 Learner: …"
    and "P1 Partner: …"; ``corrections`` are accepted findings with a suggestion."""

    scenario: str
    target_register: str
    skill_level: str = "beginner"
    explanation_language: str = "en"
    turns: tuple[str, ...] = ()
    corrections: tuple[str, ...] = ()


class StoryReviewInput(_Frozen):
    """A storytelling session to review (ADR 036). ``turns`` are labelled "R1 Learner: …" and
    "P1 Partner: …"."""

    target_register: str
    skill_level: str = "beginner"
    explanation_language: str = "en"
    topic: str | None = None
    turns: tuple[str, ...] = ()


class StoryTip(_Frozen):
    kind: str
    tip: str
    quote: str = ""
    better: str = ""


class StoryReviewOutput(_Frozen):
    polished: str
    tips: tuple[StoryTip, ...] = ()
    provider: str
    model_id: str
    prompt_version: str
    usage: ProviderUsage | None = None


class SuggestedWord(_Frozen):
    """A word the model proposed, unchecked: the caller looks it up in the dictionary."""

    word: str
    reading: str
    meaning: str
    reason: str
    turn: str = ""


class StudySuggestionOutput(_Frozen):
    words: tuple[SuggestedWord, ...]
    provider: str
    model_id: str
    prompt_version: str
    usage: ProviderUsage | None = None


class SuggestedPoint(_Frozen):
    """A grammar point from the catalogue the model proposes (ADR 033), unchecked."""

    id: str
    reason: str
    turn: str = ""


class GrammarSuggestionOutput(_Frozen):
    points: tuple[SuggestedPoint, ...]
    provider: str
    model_id: str
    prompt_version: str
    usage: ProviderUsage | None = None


DrillKind = Literal["fill_blank", "use_pattern"]


class DrillInput(_Frozen):
    """What a grammar exercise is about (ADR 033). The point comes from the catalogue."""

    kind: DrillKind
    point_id: str
    label: str
    label_ja: str
    explanation: str
    example: str
    skill_level: str = "beginner"
    target_register: str = "polite"
    explanation_language: Literal["en", "ja"] = "en"
    source_sentence: str | None = None  # the learner's line it was saved from, for a topic
    avoid: tuple[str, ...] = ()  # recent exercises for this point, not to repeat
    problem: str | None = None  # why the previous attempt was refused, when asking again


class DrillOutput(_Frozen):
    """An exercise as the model wrote it, unchecked. For ``fill_blank``, ``prompt`` is a Japanese
    sentence with one ＿＿ and ``answers`` fill it; for ``use_pattern``, ``prompt`` is what to say
    (in the explanation language) and ``answers`` are whole Japanese sentences."""

    prompt: str
    answers: tuple[str, ...]
    translation: str
    hint: str
    provider: str
    model_id: str
    prompt_version: str
    usage: ProviderUsage | None = None


class JudgeInput(_Frozen):
    kind: DrillKind
    label: str
    label_ja: str
    explanation: str
    prompt: str
    translation: str
    answers: tuple[str, ...]
    learner_answer: str
    explanation_language: Literal["en", "ja"] = "en"


class JudgeOutput(_Frozen):
    verdict: Literal["correct", "incorrect", "unsure"]
    uses_point: bool
    fits_task: bool = True
    explanation: str
    corrected: str
    provider: str
    model_id: str
    prompt_version: str
    usage: ProviderUsage | None = None


class CitationClaim(_Frozen):
    """One dictionary sense that a shown feedback item cites, with what the item claims (ADR 050).
    ``glosses`` is the sense's text exactly as the server retrieved it."""

    key: str
    word: str
    disposition: Disposition
    explanation: str
    suggestion: str | None = None
    entry_id: str
    sense_index: int = Field(ge=1)
    glosses: tuple[str, ...]


class CitationCheckInput(_Frozen):
    claims: tuple[CitationClaim, ...]
    explanation_language: Literal["en", "ja"] = "en"


CitationVerdictLabel = Literal["supports", "contradicts", "unrelated"]


class CitationVerdict(_Frozen):
    key: str
    verdict: CitationVerdictLabel


class CitationCheckOutput(_Frozen):
    verdicts: tuple[CitationVerdict, ...]
    provider: str
    model_id: str
    prompt_version: str
    usage: ProviderUsage | None = None


class FeelingOutput(_Frozen):
    """How the partner feels after their latest reply (ADR 030), unchecked."""

    feeling: str
    provider: str
    model_id: str
    prompt_version: str
    usage: ProviderUsage | None = None


class ObjectivesInput(_Frozen):
    """What a session's objectives are written for (ADR 011): server data, and the learner's own
    description of the scene if they gave one (ADR 017)."""

    scenario: str
    target_register: Register
    skill_level: str
    language: Literal["en", "ja"]  # the learner's explanation language
    restaurant: RestaurantScene | None = None
    situation: str | None = None
    partner: str | None = None


class VoiceCastingInput(_Frozen):
    """A partner to find a voice for (ADR 019), as the learner described them."""

    partner: str
    name: str
    situation: str | None = None
    voices: tuple[Voice, ...]


class VoiceCastingOutput(_Frozen):
    """The chosen voice's ID, unchecked."""

    voice: str
    provider: str
    model_id: str
    prompt_version: str
    usage: ProviderUsage | None = None


class ObjectivesOutput(_Frozen):
    """The model's objective texts, unchecked (``app.domain.objectives.clean_objectives``)."""

    texts: tuple[str, ...]
    provider: str
    model_id: str
    prompt_version: str
    usage: ProviderUsage | None = None
