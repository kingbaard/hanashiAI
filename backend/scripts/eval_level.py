"""Does the partner speak at the learner's level? (baseline for a level adapter)

Runs the production conversation prompt on the partner eval's held-out cases
(``eval_partner.CASES``), once per skill level, and measures each reply:

- sentences, mean characters per sentence, longest sentence;
- kanji: share of Japanese characters, and kanji outside the beginner kanji list;
- words: content words (Sudachi lemmas; no proper nouns, numbers or symbols) outside the
  beginner word list, as a share of words and as replies with at least one. Words the
  conversation already gave (scene facts such as the menu, earlier turns, the learner's line) are
  not counted; katakana loanwords are counted apart, since many are easy for an English speaker.

The word and kanji lists are optional TSV files (``--words``, ``--kanji``): without them those
columns show "-". Word list: ``level<TAB>writing<TAB>reading`` per line (writing may be empty for
kana-only words); a lemma matches on its dictionary form, normalized form or reading. Kanji list:
``level<TAB>kanji``. The lists stand in for a beginner syllabus; no official JLPT list has existed
since 2010, so the numbers say "outside this list", not "outside the learner's level".

Usage (from ``backend/``, with Ollama running):

    uv run python scripts/eval_level.py --runs 3
    uv run python scripts/eval_level.py --rescore ../.data/evals/level-<time>   # new lists, same replies
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import statistics
import sys
from collections.abc import Set
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from eval_partner import CASES, chat

from app.prompts import conversation as current
from app.providers.jmdict import katakana_to_hiragana
from app.providers.types import ConversationContext
from app.text.tokens import _lock, _tokenizer

LEVELS = ("beginner", "intermediate", "advanced")
# A stronger beginner instruction, to test whether the prompt alone can reach the level
# (``--beginner-prompt strong``). It names no words from the eval's replies.
STRONG_BEGINNER = (
    "The learner is a beginner (about JLPT N5-N4) and must be able to follow you."
    " Use short sentences with one idea each, and the everyday words a beginner learns first;"
    " avoid business, written or newspaper vocabulary, and say things simply instead."
    " Prefer plain polite forms (です・ます) to honorific keigo unless the scene needs it."
    " Still sound like a real person in this scene, not a teacher."
)
_KANJI = re.compile(r"[㐀-䶿一-鿿豈-﫿々]")
_JAPANESE = re.compile(r"[ぁ-ゟァ-ヿ㐀-䶿一-鿿豈-﫿々ー]")
_SENTENCE = re.compile(r"[^。！？!?\n]+[。！？!?]*")
# Interjections (うーん, あはは, へえ) are left out: fillers and laughter, not vocabulary.
_CONTENT_POS = {"名詞", "動詞", "形容詞", "形状詞", "副詞", "連体詞", "接続詞"}
_SKIP_POS2 = {"固有名詞", "数詞"}


def lora_scales(value: str) -> list[float]:
    """``--lora-scale 1`` or ``--lora-scale 1,0.5``: adapter i gets the i-th scale (llama-server)."""
    return [float(v) for v in value.split(",")]


# ------------------------------------------------------------------ lists


@dataclass
class Lists:
    words: set[str] = field(default_factory=set)  # writings and hiragana readings, any usage
    words_pos: set[tuple[str, str]] = field(default_factory=set)  # (form, Sudachi POS): that usage only
    counted: set[tuple[str, str]] = field(default_factory=set)  # off-list even if listed; POS "" = any
    kanji: set[str] = field(default_factory=set)
    word_source: str = ""
    kanji_source: str = ""


def load_lists(words: str | None, kanji: str | None, levels: set[str]) -> Lists:
    """``words``: one or more comma-separated TSV files of ``level, writing, reading[, POS]``.

    A row counts when its level is one of ``levels`` or is ``protected`` (hand-reviewed everyday
    words, see ``.data/levels/SOURCES.md``). Level ``counted`` makes a word off-list even when
    another row lists it. A POS (Sudachi's first field, e.g. 副詞) limits a row to that usage:
    ``counted, 大変, , 副詞`` counts 大変おいしい but not 仕事は大変です."""
    out = Lists()
    if words:
        for path in words.split(","):
            for line in Path(path).read_text(encoding="utf-8").splitlines():
                parts = line.split("\t")
                if len(parts) < 3:
                    continue
                forms = [w for w in (parts[1], katakana_to_hiragana(parts[2])) if w]
                pos = parts[3].strip() if len(parts) > 3 else ""
                if parts[0] == "counted":
                    out.counted.update((f, pos) for f in forms)
                elif parts[0] in levels or parts[0] == "protected":
                    if pos:
                        out.words_pos.update((f, pos) for f in forms)
                    else:
                        out.words.update(forms)
        # An entry written with a particle or ending (ゆっくりと, すぐに, ございます) also lists the
        # lemma Sudachi gives a reply's word (ゆっくり, すぐ, ござる), when it is one content word.
        for form in list(out.words):
            found = content_words(form)
            if len(found) == 1:
                out.words.update(found[0][:3])
        n = len(out.words) + len(out.words_pos)
        out.word_source = (
            f"{words} ({'+'.join(sorted(levels))}+protected, {n} forms, {len(out.counted)} counted)"
        )
    if kanji:
        for line in Path(kanji).read_text(encoding="utf-8").splitlines():
            parts = line.split("\t")
            if len(parts) >= 2 and parts[0] in levels:
                out.kanji.add(parts[1])
        out.kanji_source = f"{kanji} ({'+'.join(sorted(levels))}, {len(out.kanji)} kanji)"
    return out


# ------------------------------------------------------------------ measures


def content_words(text: str) -> list[tuple[str, str, str, str]]:
    """(dictionary form, normalized form, hiragana reading of the dictionary form, Sudachi POS)."""
    from sudachipy import SplitMode

    with _lock:
        tokens = list(_tokenizer().tokenize(text, SplitMode.C))
    out = []
    for m in tokens:
        pos = m.part_of_speech()
        if pos[0] not in _CONTENT_POS or pos[1] in _SKIP_POS2 or not _JAPANESE.search(m.surface()):
            continue
        lemma = m.dictionary_form()
        with _lock:
            reading = "".join(t.reading_form() for t in _tokenizer().tokenize(lemma, SplitMode.C))
        out.append((lemma, m.normalized_form(), katakana_to_hiragana(reading), pos[0]))
    return out


_KATAKANA_WORD = re.compile(r"^[ァ-ヿー]+$")


def given_words(context: ConversationContext) -> set[str]:
    """Words the conversation already gave the partner (scene facts such as the menu, earlier
    turns, the learner's line): reusing them is not speaking above the learner's level."""
    texts = [*current.scene_facts(context.scene), *(t.text for t in context.history), context.learner_text]
    return {form for text in texts for word in content_words(text) for form in word[:3]}


def measure(text: str, lists: Lists, given: Set[str] = frozenset()) -> dict[str, Any]:
    sentences = [s.strip() for s in _SENTENCE.findall(text) if _JAPANESE.search(s)]
    japanese = _JAPANESE.findall(text)
    kanji = _KANJI.findall(text)
    words = content_words(text)
    m: dict[str, Any] = {
        "sentences": len(sentences),
        "chars_per_sentence": statistics.mean(len(s) for s in sentences) if sentences else 0.0,
        "longest_sentence": max((len(s) for s in sentences), default=0),
        "kanji_share": len(kanji) / len(japanese) if japanese else 0.0,
        "content_words": len(words),
    }
    if lists.words:
        known = lists.words | given

        def listed(forms: set[str], pos: str) -> bool:
            if any((f, pos) in lists.counted or (f, "") in lists.counted for f in forms):
                return False
            if forms & known or any((f, pos) in lists.words_pos for f in forms):
                return True
            return any(f[:1] in "おご" and f[1:] in known for f in forms)  # お店, ご飯

        off = {lemma for lemma, norm, reading, pos in words if not listed({lemma, norm, reading}, pos)}
        m["off_list_words"] = sorted(w for w in off if not _KATAKANA_WORD.match(w))
        m["off_list_katakana"] = sorted(w for w in off if _KATAKANA_WORD.match(w))
    if lists.kanji:
        m["off_list_kanji"] = sorted(set(kanji) - lists.kanji)
    return m


# ------------------------------------------------------------------ run


@dataclass
class Sample:
    level: str
    case: str
    run: int
    text: str = ""
    error: str | None = None
    measures: dict[str, Any] = field(default_factory=dict)


async def run(args: argparse.Namespace, lists: Lists) -> list[Sample]:
    samples: list[Sample] = []
    async with httpx.AsyncClient(timeout=120) as client:
        for r in range(1, args.runs + 1):
            for case, base in CASES.items():
                for level in args.levels:
                    context = base.model_copy(update={"skill_level": level})
                    s = Sample(level=level, case=case, run=r)
                    body: dict[str, Any] = {
                        "messages": current.build_messages(context),
                        "temperature": args.temperature,
                        "max_tokens": 300,
                    }
                    if args.lora_scale is not None:
                        body["lora"] = [{"id": i, "scale": x} for i, x in enumerate(args.lora_scale)]
                    try:
                        s.text = await chat(client, args, body)
                        s.measures = measure(s.text, lists, given_words(context))
                    except (httpx.HTTPError, ValueError, KeyError) as exc:
                        s.error = f"{type(exc).__name__}: {exc}"
                    samples.append(s)
                    print(f"[{r}] {case:22} {level:12} {s.text[:40] or s.error}")
    return samples


def _mean(values: list[float], fmt: str) -> str:
    return format(statistics.mean(values), fmt) if values else "-"


def summarize(level: str, samples: list[Sample], lists: Lists) -> dict[str, str]:
    ok = [s.measures for s in samples if not s.error and s.measures]
    row = {
        "level": level,
        "replies": f"{len(ok)}/{len(samples)}",
        "sentences": _mean([m["sentences"] for m in ok], ".1f"),
        "chars/sentence": _mean([m["chars_per_sentence"] for m in ok], ".1f"),
        "longest sentence": _mean([m["longest_sentence"] for m in ok], ".1f"),
        "kanji share": _mean([100 * m["kanji_share"] for m in ok], ".0f") + "%",
        "off-list words": "-",
        "replies with off-list word": "-",
        "off-list katakana words": "-",
        "off-list kanji (per reply)": "-",
    }
    if lists.words and ok:
        off = sum(len(m["off_list_words"]) for m in ok)
        total = sum(m["content_words"] for m in ok)
        row["off-list words"] = f"{100 * off / max(total, 1):.0f}%"
        with_off = sum(bool(m["off_list_words"]) for m in ok)
        row["replies with off-list word"] = f"{100 * with_off / len(ok):.0f}%"
        kata = sum(len(m["off_list_katakana"]) for m in ok)
        row["off-list katakana words"] = f"{100 * kata / max(total, 1):.0f}%"
    if lists.kanji and ok:
        row["off-list kanji (per reply)"] = _mean([len(m["off_list_kanji"]) for m in ok], ".2f")
    return row


def _table(rows: list[dict[str, str]]) -> str:
    keys = list(rows[0])
    lines = ["| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
    return "\n".join(lines + ["| " + " | ".join(r[k] for k in keys) + " |" for r in rows])


def report(args: argparse.Namespace, samples: list[Sample], lists: Lists) -> str:
    rows = [summarize(level, [s for s in samples if s.level == level], lists) for level in args.levels]
    lines = [
        "# Level eval",
        "",
        f"Model `{args.model}` at {args.base_url}, temperature {args.temperature}, {args.runs} run(s),"
        f" {len(CASES)} held-out cases per level, production prompt `{current.PROMPT_VERSION}`."
        + (f" Adapter scales (by id) {args.lora_scale}." if args.lora_scale is not None else "")
        + (
            " Beginner instruction: the stronger test text (STRONG_BEGINNER)."
            if args.beginner_prompt == "strong"
            else ""
        ),
        f"Word list: {lists.word_source or 'none'}. Kanji list: {lists.kanji_source or 'none'}.",
        "",
        _table(rows),
        "",
    ]
    if lists.words:
        counts: dict[str, int] = {}
        for s in samples:
            if s.level == "beginner":
                for w in s.measures.get("off_list_words", []):
                    counts[w] = counts.get(w, 0) + 1
        common = sorted(counts.items(), key=lambda kv: -kv[1])[:40]
        top = ", ".join(f"{w} ×{n}" for w, n in common)
        lines += ["## Off-list words in beginner replies (most frequent)", "", top, ""]
    lines += ["## Replies", ""]
    for case in CASES:
        lines.append(f"### {case}")
        for s in samples:
            if s.case == case:
                extra = ""
                if s.measures.get("off_list_words"):
                    extra = f"  · off-list: {', '.join(s.measures['off_list_words'])}"
                lines.append(f"- {s.level} [{s.run}]: {s.text or s.error}{extra}")
        lines.append("")
    return "\n".join(lines)


def write(out_dir: Path, args: argparse.Namespace, samples: list[Sample], lists: Lists) -> None:
    with (out_dir / "results.jsonl").open("w", encoding="utf-8") as fh:
        for s in samples:
            fh.write(json.dumps(asdict(s), ensure_ascii=False) + "\n")
    (out_dir / "report.md").write_text(report(args, samples, lists), encoding="utf-8")
    rows = [summarize(level, [s for s in samples if s.level == level], lists) for level in args.levels]
    print("\n" + _table(rows) + f"\n\nReport: {out_dir / 'report.md'}")


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0] if __doc__ else None)
    p.add_argument("-m", "--model", default=os.environ.get("CONVERSATION_MODEL", "gemma4-12b-ctx8k"))
    p.add_argument("--base-url", default=os.environ.get("CONVERSATION_BASE_URL", "http://127.0.0.1:11434/v1"))
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--temperature", type=float, default=0.7)
    p.add_argument(
        "--lora-scale", type=lora_scales, help="llama-server only: adapter scales by id, e.g. 1 or 1,0.5"
    )
    p.add_argument("--words", help="word list TSVs, comma-separated: level, writing, reading[, POS]")
    p.add_argument("--kanji", help="kanji list TSV: level, kanji")
    p.add_argument("--list-levels", default="N5,N4", help="levels of the lists that count as beginner")
    p.add_argument("--out", default=str(root / ".data" / "evals"))
    p.add_argument("--levels", type=lambda v: tuple(v.split(",")), default=LEVELS, help="comma-separated")
    p.add_argument("--beginner-prompt", choices=["production", "strong"], default="production")
    p.add_argument("--rescore", metavar="DIR", help="re-measure saved replies (e.g. with new lists)")
    args = p.parse_args()
    lists = load_lists(args.words, args.kanji, set(args.list_levels.split(",")))
    if args.rescore:
        out_dir = Path(args.rescore)
        meta = json.loads((out_dir / "meta.json").read_text(encoding="utf-8"))
        for k, v in meta.items():
            setattr(args, k, v)
        samples = []
        for line in (out_dir / "results.jsonl").read_text(encoding="utf-8").splitlines():
            s = Sample(**json.loads(line))
            if not s.error:
                context = CASES[s.case].model_copy(update={"skill_level": s.level})
                s.measures = measure(s.text, lists, given_words(context))
            samples.append(s)
    else:
        out_dir = Path(args.out) / ("level-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
        out_dir.mkdir(parents=True, exist_ok=True)
        meta = {
            k: getattr(args, k)
            for k in ("model", "base_url", "runs", "temperature", "lora_scale", "levels", "beginner_prompt")
        }
        (out_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        if args.beginner_prompt == "strong":
            current._LEVEL["beginner"] = STRONG_BEGINNER
        samples = asyncio.run(run(args, lists))
    write(out_dir, args, samples, lists)


if __name__ == "__main__":
    main()
