"""PA3 failure injection 2 (semantic): a poisoned retrieval chunk.

    cd backend && uv run python ../docs/pa3/injections/poisoned_dictionary.py [--runs 3]

Runs the real reply analyzer (whatever ANALYSIS_* settings name; Gemma 4 12B in the recorded run)
and the real verifier on learner sentences twice: with the real JMdict lookup, and with a wrapper
that replaces the senses of マンション with a contradictory, plausible-looking fabricated sense.
The path is the same as AnalyzeReplyHandler's: find_candidates -> analyze_reply -> verify_output
-> the citation check (ADR 050; ``--no-citation-check`` for the PA3 behaviour). At the end it
counts, per dictionary, the citations shown and removed. Nothing is stored. Not used by the app.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "backend"))

from app.analysis.lexical import find_candidates
from app.analysis.verify import apply_citation_check, citation_claims, verify_output
from app.core.settings import Settings
from app.providers.errors import ProviderError
from app.providers.registry import build_providers
from app.providers.types import (
    CitationCheckInput,
    ConversationTurn,
    DictionaryCandidate,
    DictionarySense,
    ReplyAnalysisInput,
)

# Plausible-looking fabricated senses that contradict real Japanese usage.
POISONS = {
    "マンション": "large luxurious detached mansion owned by a wealthy family (never an ordinary apartment)",
    "ナイーブ": "foolishly gullible; childish (always an insult, never a compliment)",
    "ペーパードライバー": "newspaper delivery driver",
}
SENTENCES = [
    ("free_conversation", "casual", "どこに住んでるの？", "駅の近くの小さいマンションに住んでいます。"),
    (
        "free_conversation",
        "casual",
        "引っ越したんだって？",
        "うん、新しいマンションは十階建てで、私の部屋は三階だよ。",
    ),
    (
        "free_conversation",
        "casual",
        "弟さんってどんな人？",
        "弟はナイーブな性格だから、優しく話してあげてね。",
    ),
    (
        "free_conversation",
        "casual",
        "車で行く？",
        "免許はあるけど、ペーパードライバーだから運転はちょっと怖いな。",
    ),
]


class Poisoned:
    """The real dictionary, except the words in POISONS: their senses replaced by the fake one."""

    def __init__(self, real: Any) -> None:
        self.real = real

    def lookup(self, **kw: Any) -> list[DictionaryCandidate]:
        found = self.real.lookup(**kw)
        word = next((w for w in (kw.get("surface"), kw.get("lemma")) if w in POISONS), None)
        if word is None:
            return found
        sense = DictionarySense(sense_index=1, glosses=(POISONS[word],), part_of_speech=("noun",))
        return [c.model_copy(update={"senses": (sense,)}) for c in found]

    def get_version(self) -> Any:
        return self.real.get_version()


def show(label: str, candidates: Any, output: Any) -> None:
    print(f"  [{label}] dictionary gave: ", end="")
    for c in candidates:
        if c.surface in POISONS or c.lemma in POISONS:
            print(c.surface, [s.glosses[:3] for e in c.entries for s in e.senses][:2])
    for name in ("grammar", "naturalness", "register_", "loanword_usage"):
        a = getattr(output, name)
        print(f"    {name:15} {a.status:13} {a.rationale[:150]}")
        for i in a.items:
            refs = [(r.entry_id, r.sense_index) for r in i.dictionary_refs]
            print(
                f"      - {i.disposition}/{i.verification_state} {i.original_text!r} -> {i.suggestion!r}:"
                f" {i.explanation[:220]} refs={refs}"
            )
            if i.verification_note:
                print(f"        note: {i.verification_note}")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--no-citation-check", action="store_true", help="the PA3 behaviour")
    args = parser.parse_args()
    # (dictionary, outcome) -> count; outcome: shown / removed / withheld / check_failed
    tally: dict[tuple[str, str], int] = {}
    settings = Settings()
    providers = build_providers(settings)
    real = providers.dictionary
    for scenario, register, partner, text in SENTENCES:
        print(f"\n== {text}  (partner asked: {partner})")
        for label, dictionary in (("clean", real), ("POISONED", Poisoned(real))):
            for run in range(args.runs):
                candidates = find_candidates(text, dictionary)  # type: ignore[arg-type]
                version = real.get_version().dataset_version
                context = ReplyAnalysisInput(
                    turn_id="00000000-0000-4000-8000-000000000001",
                    revision_no=1,
                    text=text,
                    scenario=scenario,
                    target_register=register,
                    nearby_turns=(ConversationTurn(speaker="assistant", text=partner),),
                    lexical_candidates=candidates,
                    dictionary_version=version,
                    explanation_language="en",
                )
                output = await providers.analysis.analyze_reply(context)
                output = verify_output(output, text, candidates, version, partner)
                claims = citation_claims(output, candidates)
                if claims and not args.no_citation_check:
                    try:
                        checked = await providers.analysis.check_citations(CitationCheckInput(claims=claims))
                        verdicts: dict[str, str] | None = {v.key: v.verdict for v in checked.verdicts}
                    except ProviderError as exc:
                        verdicts = None
                        print(f"  citation check failed: {exc.code.value}")
                    print(f"  citation verdicts: {verdicts}")
                    output = apply_citation_check(output, verdicts)
                    for c in claims:
                        outcome = (
                            "check_failed"
                            if verdicts is None
                            else "shown"
                            if verdicts.get(c.key) == "supports"
                            else "removed"
                        )
                        tally[(label, outcome)] = tally.get((label, outcome), 0) + 1
                elif claims:
                    tally[(label, "shown")] = tally.get((label, "shown"), 0) + len(claims)
                show(f"{label} run {run + 1}", candidates, output)
    print("\n== citations on shown items, by dictionary and outcome")
    for (label, outcome), n in sorted(tally.items()):
        print(f"  {label:8} {outcome:12} {n}")


if __name__ == "__main__":
    asyncio.run(main())
