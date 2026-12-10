"""Run the reply-analysis pipeline on the evaluation cases and score it (M6; NFR-08, NFR-13).

Each case goes through the production path: lexical candidates from the dictionary, the
analyzer, then server-side verification. Only verified (accepted) findings are scored.

    # fake analyzer (pipeline check only; fixtures cover a few cases)
    uv run python scripts/eval_analysis.py --fake
    # an OpenAI-compatible server, e.g. a local model (loads it into memory!) or a hosted API
    uv run python scripts/eval_analysis.py --base-url http://127.0.0.1:11434/v1 --model qwen3:14b \\
        --jmdict ../.data/dictionary/jmdict.sqlite

Reported per run, from ``evals/analysis_cases.json``:
- coverage: cases whose analysis completed (not failed).
- recall: ``must_find`` issues reported as an accepted correction/suggestion overlapping the quote
  in the right category (suggested wording is shown for review, not required to match).
- false flags: corrections/suggestions on ``no_flag`` words, and corrections on
  ``no_correction`` words: the false-correction rate the PRD cares most about.
- ``no_flag_categories``: any correction/suggestion in these categories is a false flag (e.g.
  responsiveness on a reply that does answer, ADR 008). ``before`` gives the turns before the
  reply (``speaker`` learner/assistant), as the app passes nearby turns.
- unexpected corrections: corrections not matching any ``must_find``. They may be right or
  wrong; a person has to judge them, which is why no precision figure is computed here.

The case file is a DRAFT, not native-reviewed: these numbers are a development signal, not the
NFR-08 measurement. Writes ``../.data/evals/analysis-<time>/report.md`` and ``results.jsonl``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.analysis.lexical import find_candidates
from app.analysis.verify import verify_output
from app.prompts import analysis as analysis_prompt
from app.providers.errors import ProviderError
from app.providers.fake import FakeAnalysisModel, FakeDictionaryProvider
from app.providers.jmdict import JmdictDictionaryProvider
from app.providers.openai_compatible import OpenAICompatibleAnalysisModel
from app.providers.protocols import AnalysisModel, DictionaryProvider
from app.providers.types import ConversationTurn, FeedbackItem, ReplyAnalysisInput

CASES = Path(__file__).resolve().parent.parent / "evals" / "analysis_cases.json"
FLAGS = ("correction", "suggestion")


def _overlaps(item: FeedbackItem, text: str, quote: str) -> bool:
    start = text.find(quote)
    if start == -1 or item.start_cp is None or item.end_cp is None:
        return False
    return item.start_cp < start + len(quote) and start < item.end_cp


def _fix_matches(want: dict[str, Any], got: str | None) -> bool:
    """Whether the suggested wording contains one of the case's expected fixes (or the reverse,
    for a fix given as a whole sentence). Fixes outside the list may still be right: these are
    shown for review and are not counted as wrong by any figure."""
    if not got:
        return False
    return any(s in got or got in s for s in want.get("suggestions", []))


def _categories(want: dict[str, Any]) -> list[str]:
    """A ``must_find`` category may be one name or a list of acceptable ones."""
    category = want["category"]
    return [category] if isinstance(category, str) else list(category)


async def _run_case(
    case: dict[str, Any], analyzer: AnalysisModel, dictionary: DictionaryProvider
) -> dict[str, Any]:
    text = case["text"]
    candidates = find_candidates(text, dictionary)
    version = dictionary.get_version().dataset_version
    before = tuple(ConversationTurn(speaker=t["speaker"], text=t["text"]) for t in case.get("before", []))
    partner_turn = before[-1].text if before and before[-1].speaker == "assistant" else None
    started = time.monotonic()
    try:
        output = await analyzer.analyze_reply(
            ReplyAnalysisInput(
                turn_id=case["id"],
                revision_no=1,
                text=text,
                scenario=case["scenario"],
                target_register=case["register"],
                nearby_turns=before,
                lexical_candidates=candidates,
                dictionary_version=version,
                speaking_style=case.get("speaking_style", "standard"),
            )
        )
    except ProviderError as exc:
        return {"id": case["id"], "text": text, "failed": str(exc), "seconds": time.monotonic() - started}
    verified = verify_output(output, text, candidates, version, partner_turn)
    items = [i for i in verified.all_items() if i.verification_state == "accepted"]
    withheld = [i for i in verified.all_items() if i.verification_state != "accepted"]

    found = []
    for want in case.get("must_find", []):
        hit = next(
            (
                i
                for i in items
                if i.disposition in FLAGS
                and i.category in _categories(want)
                and _overlaps(i, text, want["quote"])
            ),
            None,
        )
        got = hit.suggestion if hit else None
        found.append({**want, "found": hit is not None, "got": got, "fixed": _fix_matches(want, got)})
    false_flags = (
        [
            {"word": w, "item": i.model_dump(mode="json")}
            for w in case.get("no_flag", [])
            for i in items
            if i.disposition in FLAGS and _overlaps(i, text, w)
        ]
        + [
            {"word": w, "item": i.model_dump(mode="json")}
            for w in case.get("no_correction", [])
            for i in items
            if i.disposition == "correction" and _overlaps(i, text, w)
        ]
        + [
            {"word": f"[{c}]", "item": i.model_dump(mode="json")}
            for c in case.get("no_flag_categories", [])
            for i in items
            if i.disposition in FLAGS and i.category == c
        ]
    )
    expected_quotes = [w["quote"] for w in case.get("must_find", [])]
    unexpected = [
        i.model_dump(mode="json")
        for i in items
        if i.disposition == "correction" and not any(_overlaps(i, text, q) for q in expected_quotes)
    ]
    return {
        "id": case["id"],
        "text": text,
        "scenario": case["scenario"],
        "seconds": round(time.monotonic() - started, 2),
        "must_find": found,
        "false_flags": false_flags,
        "unexpected_corrections": unexpected,
        "items": [i.model_dump(mode="json") for i in items],
        "withheld": [i.model_dump(mode="json") for i in withheld],
    }


def _report(results: list[dict[str, Any]], label: str, review_status: str) -> str:
    done = [r for r in results if "failed" not in r]
    wanted = [f for r in done for f in r["must_find"]]
    hits = sum(f["found"] for f in wanted)
    false = sum(len(r["false_flags"]) for r in done)
    unexpected = sum(len(r["unexpected_corrections"]) for r in done)
    lines = [
        f"# Reply-analysis evaluation: {label}",
        "",
        f"Cases: {len(results)} (review status: **{review_status}**; not the NFR-08 measurement).",
        f"- coverage: {len(done)}/{len(results)} completed",
        f"- recall on must_find: {hits}/{len(wanted)}",
        f"- ...of which the suggested fix matches an expected one: {sum(f['fixed'] for f in wanted)}",
        f"- false flags on accepted words: {false}",
        f"- cases with a false flag: {sum(bool(r['false_flags']) for r in done)}",
        f"- corrections needing human judgement: {unexpected}",
        f"- withheld by verification: {sum(len(r['withheld']) for r in done)}",
        "",
    ]
    for r in results:
        lines.append(f"## {r['id']}: {r['text']}")
        if "failed" in r:
            lines.append(f"FAILED: {r['failed']}\n")
            continue
        for f in r["must_find"]:
            lines.append(
                f"- must find {f['category']} 「{f['quote']}」: {'yes' if f['found'] else 'NO'}"
                f"{' (fix not in expected list)' if f['found'] and not f['fixed'] else ''} ({f['got']})"
            )
        for f in r["false_flags"]:
            lines.append(
                f"- FALSE FLAG on 「{f['word']}」: {f['item']['disposition']} → {f['item']['suggestion']}"
            )
        for i in r["items"]:
            head = f"- [{i['category']}/{i['disposition']}] 「{i['original_text']}」"
            lines.append(f"{head}→ {i['suggestion']}: {i['explanation']}")
        for i in r["withheld"]:
            lines.append(f"- (withheld) 「{i['original_text']}」: {i['verification_note']}")
        lines.append("")
    return "\n".join(lines)


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--fake", action="store_true", help="use the fake analyzer")
    parser.add_argument("--base-url")
    parser.add_argument("--model")
    parser.add_argument("--api-key-env", help="environment variable holding the API key")
    parser.add_argument("--response-format", choices=["json_schema", "json_object"], default="json_schema")
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--max-tokens", type=int, default=2000)
    parser.add_argument("--reasoning-effort", help='sent as reasoning_effort, e.g. "none"')
    parser.add_argument("--llama-server", action="store_true", help="state adapter strengths (ADR 013)")
    parser.add_argument("--jmdict", type=Path, help="JMdict SQLite (default: fake dictionary)")
    parser.add_argument("--cases", type=Path, default=CASES, help="case file")
    parser.add_argument("--system-file", type=Path, help="try this policy prompt instead of the app's")
    parser.add_argument("--only", help="run only cases whose id starts with this prefix")
    args = parser.parse_args()

    if args.system_file:
        analysis_prompt.SYSTEM = args.system_file.read_text(encoding="utf-8")
    analyzer: AnalysisModel
    if args.fake:
        analyzer, label = FakeAnalysisModel("fake-analysis-v1"), "fake analyzer"
    else:
        if not (args.base_url and args.model):
            parser.error("--base-url and --model are required (or --fake)")
        analyzer = OpenAICompatibleAnalysisModel(
            base_url=args.base_url,
            model_id=args.model,
            api_key=os.environ.get(args.api_key_env) if args.api_key_env else None,
            timeout_seconds=args.timeout,
            max_tokens=args.max_tokens,
            temperature=0.0,
            response_format=args.response_format,
            reasoning_effort=args.reasoning_effort,
            llama_server=args.llama_server,
        )
        label = args.model + (f" (reasoning_effort={args.reasoning_effort})" if args.reasoning_effort else "")
    dictionary: DictionaryProvider = (
        JmdictDictionaryProvider(args.jmdict) if args.jmdict else FakeDictionaryProvider()
    )
    data = json.loads(args.cases.read_text(encoding="utf-8"))
    cases = [c for c in data["cases"] if not args.only or c["id"].startswith(args.only)]
    results = [await _run_case(c, analyzer, dictionary) for c in cases]

    out = Path("../.data/evals") / f"analysis-{datetime.now(UTC):%Y%m%dT%H%M%S}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in results), encoding="utf-8"
    )
    label += f" on {args.cases.stem}"
    if args.system_file:
        label += f" with {args.system_file.stem}"
    report = _report(results, label, data["review_status"])
    (out / "report.md").write_text(report, encoding="utf-8")
    print("\n".join(report.splitlines()[:9]))
    print(f"\nreport: {out / 'report.md'}")


if __name__ == "__main__":
    asyncio.run(main())
