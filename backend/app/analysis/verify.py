"""Server-side verification of analyzer output (M6; FR-033, FR-034, FR-066, FR-067, TDD §6.1).

The model's output is schema-valid by the time it gets here; this checks it against the text
and the dictionary lookups that were actually made, and withholds (``abstained``) what it
cannot support instead of showing it. It never invents feedback and never upgrades an item to
a more severe label. Deterministic checks only: they catch fabricated quotes, dictionary
references that were never retrieved, and inconsistent labels; they cannot tell whether a
well-formed correction is linguistically right (that needs the native-reviewed benchmark).

Rules, per item:

1. The quote must occur in the analyzed text. A wrong or missing span is repaired from the
   quote (nearest occurrence); a quote that is not in the text withholds the item.
2. Dictionary references are kept only if that entry and sense were in the lookup results given
   to the analyzer, and are stamped with the dictionary release used. Others are removed.
3. ``correction`` is a grammar or loanword-meaning label. In naturalness and register it
   becomes ``suggestion``: those are choices, not errors (AT-02).
4. A correction or suggestion needs a replacement that differs from the quote.
5. Loanword items need a kind and usage status that agree with the label: ``appropriate`` is
   ``correct``, ``uncertain`` is ``uncertain``, ``context_limited`` is at most a suggestion.
6. The model cannot mark items ``disputed`` (that is the learner's action).
7. Responsiveness items (ADR 008) must quote the partner's question in ``partner_question``, and
   that quote must be in the partner's turn just before the reply, as the learner heard it.
   Without such a turn the category is not assessed. A correction stays a correction: leaving
   a direct question unanswered is a failed exchange, not a style choice.

8. (ADR 050, after the rules above) A citation must also be supported by what the cited sense
   says, judged by a separate model call on the sense text alone
   (``citation_claims`` / ``apply_citation_check``). Only ``supports`` keeps a citation. A
   correction or suggestion whose citation is contradicted is withheld: its stated reason is
   contradicted by its own source. A ``correct`` item keeps its verdict but loses the
   citation. If the check could not run, every citation is removed and the items stay: the
   feedback is shown without a source rather than with an unchecked one.

Item IDs are reassigned per category (``grammar-1`` …) so they are unique within a run.
"""

from __future__ import annotations

from collections.abc import Mapping

from app.providers.types import (
    CATEGORIES,
    CategoryAssessment,
    CitationClaim,
    DictionaryRef,
    FeedbackItem,
    LexicalCandidate,
    ReplyAnalysisOutput,
)

ACTIONABLE = ("correction", "suggestion")


def _locate(text: str, quote: str, near: int | None) -> tuple[int, int] | None:
    """Code-point span of ``quote`` in ``text``; the occurrence nearest ``near`` if several."""
    if not quote:
        return None
    starts: list[int] = []
    i = text.find(quote)
    while i != -1:
        starts.append(i)
        i = text.find(quote, i + 1)
    if not starts:
        return None
    start = min(starts, key=lambda s: abs(s - near)) if near is not None else starts[0]
    return start, start + len(quote)  # Python str offsets are code points


def _withhold(item: FeedbackItem, note: str) -> FeedbackItem:
    return item.model_copy(update={"verification_state": "abstained", "verification_note": note})


def _squash(text: str) -> str:
    return "".join(text.split())


def _verify_item(
    item: FeedbackItem,
    category: str,
    text: str,
    retrieved: set[tuple[str, int]],
    dictionary_version: str | None,
    partner_turn: str | None = None,
) -> FeedbackItem:
    notes: list[str] = []
    update: dict[str, object] = {"category": category}

    # 1. span
    start, end = item.start_cp, item.end_cp
    if start is None or end is None or text[start:end] != item.original_text:
        found = _locate(text, item.original_text, start)
        if found is None:
            return _withhold(
                item.model_copy(update={**update, "start_cp": None, "end_cp": None}),
                "The quoted words are not in this transcript.",
            )
        update["start_cp"], update["end_cp"] = found
        if start is not None:
            notes.append("Position corrected to match the quoted words.")

    # 2. dictionary references
    kept = tuple(
        DictionaryRef(entry_id=r.entry_id, sense_index=r.sense_index, dataset_version=dictionary_version)
        for r in item.dictionary_refs
        if (r.entry_id, r.sense_index) in retrieved and dictionary_version
    )
    if len(kept) != len(item.dictionary_refs):
        notes.append("A dictionary reference that was not looked up was removed.")
    update["dictionary_refs"] = kept

    # 3. corrections only for grammar and loanword meaning
    disposition = item.disposition
    if disposition == "correction" and category in ("naturalness", "register"):
        disposition = "suggestion"
        notes.append(f"{category.capitalize()} points are suggestions, not errors.")
    update["disposition"] = disposition
    verified = item.model_copy(update=update)
    if notes:
        verified = verified.model_copy(update={"verification_note": " ".join(notes)})

    if item.verification_state != "accepted":
        # 6. the model may abstain itself; it may not claim a learner dispute
        return verified.model_copy(
            update={
                "verification_state": "abstained",
                "verification_note": verified.verification_note
                or "The analyzer was not confident enough to show this point.",
            }
        )

    # 4. actionable items need a real replacement
    if disposition in ACTIONABLE and (
        not item.suggestion or item.suggestion.strip() == item.original_text.strip()
    ):
        return _withhold(verified, "No replacement wording was given, so this point is not shown.")

    # 5. loanword labels must agree
    if category == "loanword_usage":
        status, kind = item.usage_status, item.lexical_kind
        if status is None or kind is None:
            return _withhold(verified, "The loanword assessment was incomplete.")
        allowed = {
            "appropriate": ("correct",),
            "uncertain": ("uncertain",),
            "context_limited": ("suggestion",),
            "meaning_mismatch": ("correction", "suggestion"),
        }[status]
        if disposition not in allowed:
            return _withhold(verified, "The loanword assessment contradicted itself.")

    # 7. responsiveness needs the partner's real question
    if category == "responsiveness" and disposition != "correct":
        asked = _squash(item.partner_question or "")
        if not asked or partner_turn is None or asked not in _squash(partner_turn):
            return _withhold(
                verified,
                "The partner's question it refers to is not in what the partner said just before.",
            )
    elif item.partner_question is not None:
        verified = verified.model_copy(update={"partner_question": None})
    return verified


def verify_output(
    output: ReplyAnalysisOutput,
    text: str,
    candidates: tuple[LexicalCandidate, ...],
    dictionary_version: str | None,
    partner_turn: str | None = None,
) -> ReplyAnalysisOutput:
    """``partner_turn``: the AI partner's turn just before the reply, as the learner heard it, or
    None if the reply does not follow one (then responsiveness is not assessed)."""
    retrieved = {(e.entry_id, s.sense_index) for c in candidates for e in c.entries for s in e.senses}
    assessments: dict[str, CategoryAssessment] = {}
    for category in CATEGORIES:
        assessment = _assessment(output, category)
        if category == "responsiveness" and partner_turn is None:
            assessments[category] = CategoryAssessment(
                status="not_assessed",
                rationale="This reply does not follow a turn by the partner.",
                items=tuple(
                    _withhold(i.model_copy(update={"id": f"{category}-{n}"}), "No partner turn to answer.")
                    for n, i in enumerate(assessment.items, start=1)
                ),
            )
            continue
        items = tuple(
            _verify_item(item, category, text, retrieved, dictionary_version, partner_turn).model_copy(
                update={"id": f"{category}-{n}"}
            )
            for n, item in enumerate(assessment.items, start=1)
        )
        assessments[category] = CategoryAssessment(
            status=_status(assessment.status, items), rationale=assessment.rationale, items=items
        )
    return _with(output, assessments)


def _status(status: str, items: tuple[FeedbackItem, ...]) -> str:
    shown = [i for i in items if i.verification_state == "accepted"]
    if any(i.disposition in ACTIONABLE for i in shown):
        return "issues_found"
    if status == "issues_found":
        # Every problem the model reported was withheld or was not actionable.
        return "uncertain"
    return status


def _assessment(output: ReplyAnalysisOutput, category: str) -> CategoryAssessment:
    found: CategoryAssessment = getattr(output, "register_" if category == "register" else category)
    return found


def _with(output: ReplyAnalysisOutput, assessments: Mapping[str, CategoryAssessment]) -> ReplyAnalysisOutput:
    return output.model_copy(
        update={("register_" if c == "register" else c): a for c, a in assessments.items()}
    )


# ------------------------------------------------------------------ cited senses (ADR 050)


def _ref_key(item: FeedbackItem, ref: DictionaryRef) -> str:
    return f"{item.id}/{ref.entry_id}#{ref.sense_index}"


def citation_claims(
    output: ReplyAnalysisOutput, candidates: tuple[LexicalCandidate, ...]
) -> tuple[CitationClaim, ...]:
    """One claim per citation on a shown item of a verified output, with the cited sense's
    retrieved text. Empty when nothing shown cites the dictionary (no model call is needed)."""
    glosses = {
        (e.entry_id, s.sense_index): s.glosses for c in candidates for e in c.entries for s in e.senses
    }
    claims: list[CitationClaim] = []
    for category in CATEGORIES:
        for item in _assessment(output, category).items:
            if item.verification_state != "accepted":
                continue
            for ref in item.dictionary_refs:
                text = glosses.get((ref.entry_id, ref.sense_index))
                if text is None:
                    continue  # cannot happen after verify_output; then the ref is dropped below
                claims.append(
                    CitationClaim(
                        key=_ref_key(item, ref),
                        word=item.original_text,
                        disposition=item.disposition,
                        explanation=item.explanation,
                        suggestion=item.suggestion,
                        entry_id=ref.entry_id,
                        sense_index=ref.sense_index,
                        glosses=text,
                    )
                )
    return tuple(claims)


def _note(item: FeedbackItem, note: str) -> str:
    return f"{item.verification_note} {note}" if item.verification_note else note


def apply_citation_check(
    output: ReplyAnalysisOutput, verdicts: Mapping[str, str] | None
) -> ReplyAnalysisOutput:
    """Apply the citation check's verdicts (claim key -> verdict) to a verified output.
    ``verdicts`` None means the check could not run: every citation on a shown item is removed.
    A key with no verdict counts as unchecked and its citation is removed."""
    assessments: dict[str, CategoryAssessment] = {}
    for category in CATEGORIES:
        assessment = _assessment(output, category)
        items: list[FeedbackItem] = []
        for item in assessment.items:
            if item.verification_state != "accepted" or not item.dictionary_refs:
                items.append(item)
                continue
            if verdicts is None:
                items.append(
                    item.model_copy(
                        update={
                            "dictionary_refs": (),
                            "verification_note": _note(
                                item, "The dictionary citation could not be checked, so it is not shown."
                            ),
                        }
                    )
                )
                continue
            said = {ref: verdicts.get(_ref_key(item, ref)) for ref in item.dictionary_refs}
            kept = tuple(ref for ref, v in said.items() if v == "supports")
            contradicted = any(v == "contradicts" for v in said.values())
            if contradicted and item.disposition in ACTIONABLE:
                items.append(
                    _withhold(
                        item.model_copy(update={"dictionary_refs": kept}),
                        _note(
                            item, "The dictionary sense it cites says otherwise, so this point is not shown."
                        ),
                    )
                )
                continue
            if len(kept) == len(item.dictionary_refs):
                items.append(item)
                continue
            note = (
                "The dictionary sense it cited says otherwise, so the citation was removed."
                if contradicted
                else "A cited dictionary sense did not support this point, so the citation was removed."
            )
            items.append(
                item.model_copy(update={"dictionary_refs": kept, "verification_note": _note(item, note)})
            )
        assessments[category] = CategoryAssessment(
            status=_status(assessment.status, tuple(items)),
            rationale=assessment.rationale,
            items=tuple(items),
        )
    return _with(output, assessments)
