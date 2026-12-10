"""Preference data for a beginner-level partner adapter (DPO), chosen mostly automatically.

The production prompt already asks for beginner Japanese, and the partner ignores it
(``eval_level.py``: off-list words at every level the same). Here the level checker of
``eval_level.py`` picks the pairs instead of a person:

1. ``situations``: self-play conversations with a simulated beginner (``SELF_PLAY``), more than
   half in polite scenes, cut at every learner turn. Learner lines of the held-out eval cases are
   refused.
2. ``candidates``: up to eight distinct, clean partner replies per situation from the production
   prompt (on-policy, temperature 1.0), each measured: content words outside the beginner list
   (scene, history and the learner's words are allowed), off-list kanji, longest sentence,
   question ending, helper phrases, plain form in a polite scene.
3. ``pairs``: per situation, the chosen reply is the simplest acceptable candidate; rejected are
   up to two candidates with clearly more off-list words. Guards against what sank the person
   pilot (DPO amplifies any side difference between chosen and rejected):
   - chosen has at most one off-list word (the lists miss some everyday words), no helper
     phrases and, in a polite scene, is not plain-only; rejected has two off-list words more;
   - question endings are balanced over the data: as many pairs where only chosen ends in a
     question as pairs where only rejected does;
   - chosen is at least ``--min-length-ratio`` of the rejected reply's length.
   In polite scenes, a plain-only candidate is also paired against the chosen one (register).
   A spot-check sheet of random pairs is written (``spotcheck.md`` / ``spotcheck.json``).
3b. ``minimal`` (replaces 3; same output files): the rejected reply is an on-policy candidate
   with off-list words, the chosen one is the same reply rewritten by the model into beginner
   words, kept only if it passes the checks: fewer off-list words, same question ending, not
   plain-only in a polite scene, no helper phrases, no brackets, 60-130% of the length, and the
   same opening reaction. v2 (9 Dec, after the user's blind rating preferred no adapter 44-29):
   the rewrite keeps the reaction and simplifies only the information; originals need at least
   three off-list words (dense replies, where the adapter helped); everyday words the user
   reviewed are allowed (``WORD_LISTS``).
3c. ``review`` (optional, before the spot-check): applies a reviewer's ``review.json`` (reject a
   rewrite, or make a small fix) and draws the spot-check sample from the reviewed pairs.
4. ``split``: combines batches into ``--out``, dropping the pairs marked "bad" in each batch's
   spot-check, and writes ``pairs_train.jsonl`` / ``pairs_val.jsonl``, 90/10 by situation, for
   ``training/train_partner_dpo.py``.

Usage (from ``backend/``, with Ollama running the production model):

    uv run python scripts/level_dpo.py situations
    uv run python scripts/level_dpo.py candidates ../.data/dpo/level-beginner-<time>
    uv run python scripts/level_dpo.py pairs ../.data/dpo/level-beginner-<time>
    (fill spotcheck.json: "ok" or "bad" per pair)
    uv run python scripts/level_dpo.py split ../.data/dpo/level-beginner-<time>
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
import sys
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from eval_level import given_words, load_lists, measure
from eval_partner import CASES as HELD_OUT
from eval_partner import heuristics
from partner_dpo import (
    _LATIN,
    _SENTENCE,
    DATA,
    A,
    L,
    chat,
    context,
    learner_line,
    learner_system,
    rebuild,
    similar,
)
from partner_dpo import clean as clean_text

from app.prompts import conversation as prompt

LEVELS_ROOT = DATA.parent / "levels"
# The beginner list, the reviewed everyday words, and usages counted although listed (SOURCES.md).
WORD_LISTS = ",".join(str(LEVELS_ROOT / f) for f in ("beginner_vocab.tsv", "protected.tsv", "counted.tsv"))
POLITE = {"polite", "formal"}

# id prefix, scenario, register; each played ``--per-setting`` times with different sessions.
SELF_PLAY: list[tuple[str, str, str]] = [
    ("free-cas", "free_conversation", "casual"),
    ("free-pol", "free_conversation", "polite"),
    ("rest-pol", "restaurant", "polite"),
    ("trav-pol", "travel", "polite"),
    ("work-pol", "work_school", "polite"),
]

_PLAIN = re.compile(r"(だね|だよ|もんね|じゃん|んだ[。！？]|だ[。！？]|よね[。！？]|かな[。？]|ね[。！？])")
_POLITE_FORM = re.compile(r"(です|ます|でした|ました|ません|でしょう|ございます|ください)")


# Rewrites sometimes add furigana in brackets, 機械（きかい）: never wanted in spoken replies.
_BRACKETS = re.compile(r"[（(）)]")


def plain_only(text: str) -> bool:
    return bool(_PLAIN.search(text)) and not _POLITE_FORM.search(text)


# ------------------------------------------------------------------ step 1


async def make_situations(args: argparse.Namespace) -> None:
    out = Path(args.out) if args.out else DATA / f"level-beginner-{datetime.now():%Y%m%d-%H%M%S}"
    out.mkdir(parents=True, exist_ok=True)
    held_out = {c.learner_text for c in HELD_OUT.values()}
    conversations, situations = [], []
    async with httpx.AsyncClient(timeout=180) as client:
        for prefix, scenario, register in SELF_PLAY:
            for k in range(args.per_setting):
                cid = f"{prefix}-{k}"
                sid = uuid.uuid5(uuid.NAMESPACE_URL, f"hanashi-level-dpo/{cid}/{args.seed}")
                sys_l = learner_system(scenario, register, "beginner")
                turns: list[tuple[str, str]] = []
                for _ in range(args.turns):
                    msgs = [{"role": "system", "content": sys_l}]
                    msgs += [{"role": "assistant" if s == L else "user", "content": t} for s, t in turns]
                    if not turns:
                        msgs.append({"role": "user", "content": "（会話が始まります。最初の一言をどうぞ。）"})
                    line = ""
                    for _try in range(3):
                        line = learner_line(await chat(client, args, msgs, 0.9))
                        if line and not _LATIN.search(unicodedata.normalize("NFKC", line)):
                            break
                    if not line:
                        break
                    reply = await chat(
                        client,
                        args,
                        prompt.build_messages(context(sid, scenario, register, "beginner", line, turns)),
                        args.temperature,
                    )
                    turns += [(L, line), (A, reply)]
                conversations.append({"id": cid, "session_id": str(sid), "turns": [list(t) for t in turns]})
                for i, (speaker, text) in enumerate(turns):
                    if speaker != L or text in held_out:
                        continue
                    situations.append(
                        {
                            "id": f"{cid}-{i // 2}",
                            "kind": "ordinary",
                            "session_id": str(sid),
                            "scenario": scenario,
                            "register": register,
                            "level": "beginner",
                            "history": [list(t) for t in turns[:i]],
                            "learner": text,
                        }
                    )
                print(f"self-play {cid}: {len(turns) // 2} learner turns", flush=True)
    (out / "conversations.json").write_text(json.dumps(conversations, ensure_ascii=False, indent=1))
    with (out / "situations.jsonl").open("w") as f:
        for s in situations:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
    print(f"{len(situations)} situations -> {out}")


# ------------------------------------------------------------------ step 2


def score(text: str, s: dict[str, Any], lists: Any, given: set[str]) -> dict[str, Any]:
    m = measure(text, lists, given)
    h = heuristics(text)
    return {
        # katakana words count here (コスパ, リフレッシュ): a beginner may not know them either
        "off_words": m["off_list_words"] + m["off_list_katakana"],
        "off_kanji": m["off_list_kanji"],
        "longest": m["longest_sentence"],
        "chars": h["chars"],
        "ends_question": h["ends_question"],
        "helper": bool(h["helper_phrases"]),
        "plain_only": s["register"] in POLITE and plain_only(text),
    }


async def make_candidates(args: argparse.Namespace) -> None:
    out = Path(args.dir)
    lists = load_lists(WORD_LISTS, str(LEVELS_ROOT / "jlpt_kanji.tsv"), {"N5", "N4"})
    situations = [json.loads(line) for line in (out / "situations.jsonl").open()]
    with (out / "candidates.jsonl").open("w") as f:
        async with httpx.AsyncClient(timeout=180) as client:
            for n, s in enumerate(situations, 1):
                ctx = rebuild(s)
                msgs = prompt.build_messages(ctx)
                given = given_words(ctx)
                good: list[str] = []
                for _attempt in range(args.attempts):
                    text = await chat(client, args, msgs, args.sample_temperature)
                    if clean_text(text) and all(similar(text, g) < args.max_similarity for g in good):
                        good.append(text)
                    if len(good) == args.per:
                        break
                cands = [{"text": t, **score(t, s, lists, given)} for t in good]
                row = {**s, "prompt_version": prompt.PROMPT_VERSION, "messages": msgs, "candidates": cands}
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                f.flush()
                offs = sorted(len(c["off_words"]) for c in cands)
                print(
                    f"{n}/{len(situations)} {s['id']}: {len(cands)} candidates, off-list words {offs}",
                    flush=True,
                )


# ------------------------------------------------------------------ step 3


def acceptable(c: dict[str, Any], max_off: int) -> bool:
    return len(c["off_words"]) <= max_off and not c["helper"] and not c["plain_only"]


def simplest(cands: list[dict[str, Any]], max_off: int) -> dict[str, Any] | None:
    ok = [c for c in cands if acceptable(c, max_off)]
    return min(ok, key=lambda c: (len(c["off_words"]), len(c["off_kanji"]), c["longest"])) if ok else None


def balance_questions(rows: list[dict[str, Any]], rng: random.Random) -> list[dict[str, Any]]:
    """Keep as many pairs whose chosen reply alone ends in a question as pairs whose rejected
    reply alone does, so that the data as a whole does not reward (or punish) asking."""
    q_chosen = [r for r in rows if r["chosen_q"] and not r["rejected_q"]]
    q_rejected = [r for r in rows if r["rejected_q"] and not r["chosen_q"]]
    n = min(len(q_chosen), len(q_rejected))
    drop = {
        id(r) for r in rng.sample(q_chosen, len(q_chosen) - n) + rng.sample(q_rejected, len(q_rejected) - n)
    }
    return [r for r in rows if id(r) not in drop]


def make_pairs(args: argparse.Namespace) -> None:
    out = Path(args.dir)
    rng = random.Random(args.seed)  # noqa: S311 - sampling, not security
    lists = load_lists(WORD_LISTS, str(LEVELS_ROOT / "jlpt_kanji.tsv"), {"N5", "N4"})
    rows: list[dict[str, Any]] = []
    stats = {"situations": 0, "no_chosen": 0, "no_rejected": 0}
    for line in (out / "candidates.jsonl").open():
        it = json.loads(line)
        stats["situations"] += 1
        given = given_words(rebuild(it))  # re-measured, so list and checker fixes apply
        it["candidates"] = [{**c, **score(c["text"], it, lists, given)} for c in it["candidates"]]
        chosen = simplest(it["candidates"], args.max_chosen_off)
        if chosen is None:
            stats["no_chosen"] += 1
            continue
        need = len(chosen["off_words"]) + args.min_gap
        rejected = [
            c
            for c in it["candidates"]
            if len(c["off_words"]) >= need and chosen["chars"] >= args.min_length_ratio * c["chars"]
        ]
        rejected.sort(key=lambda c: -len(c["off_words"]))
        picks = [(c, "level") for c in rejected[: args.per_situation]]
        taken = [c for c, _ in picks]
        picks += [(c, "register") for c in it["candidates"] if c["plain_only"] and c not in taken][:1]
        if not picks:
            stats["no_rejected"] += 1
        for c, how in picks:
            rows.append(
                {
                    "prompt": it["messages"],
                    "chosen": [{"role": "assistant", "content": chosen["text"]}],
                    "rejected": [{"role": "assistant", "content": c["text"]}],
                    "situation": it["id"],
                    "kind": it["kind"],
                    "how": how,
                    "prompt_version": it["prompt_version"],
                    "chosen_off": chosen["off_words"],
                    "rejected_off": c["off_words"],
                    "chosen_q": chosen["ends_question"],
                    "rejected_q": c["ends_question"],
                    "chosen_chars": chosen["chars"],
                    "rejected_chars": c["chars"],
                }
            )
    before = len(rows)
    rows = balance_questions(rows, rng)
    stats["dropped_for_question_balance"] = before - len(rows)
    write_pairs(out, rows, args, rng, stats)


def write_pairs(
    out: Path, rows: list[dict[str, Any]], args: argparse.Namespace, rng: random.Random, stats: dict[str, int]
) -> None:
    with (out / "pairs_all.jsonl").open("w") as f:
        for i, r in enumerate(rows, 1):
            f.write(json.dumps({"pair": i, **r}, ensure_ascii=False) + "\n")
    sample = sorted(rng.sample(range(1, len(rows) + 1), min(args.spotcheck, len(rows))))
    (out / "spotcheck.md").write_text(spot_sheet(rows, sample))
    (out / "spotcheck.json").write_text("{\n" + ",\n".join(f'"{i}": ""' for i in sample) + "\n}\n")
    hows = {h: sum(r["how"] == h for r in rows) for h in sorted({r["how"] for r in rows})}
    if rows:

        def mean(k: str) -> float:
            return sum(float(r[k]) for r in rows) / len(rows)

        print(
            f"chosen vs rejected: chars {mean('chosen_chars'):.0f} vs {mean('rejected_chars'):.0f},"
            f" ends in question {100 * mean('chosen_q'):.0f}% vs {100 * mean('rejected_q'):.0f}%"
        )
    print(f"{stats}; pairs {len(rows)} {hows}; spot-check {len(sample)} -> {out / 'spotcheck.md'}")


# ------------------------------------------------------------------ step 3b: minimal pairs

SIMPLIFY_SYSTEM = """You rewrite a reply in a spoken Japanese conversation for a beginner learner
(about JLPT N5-N4), in the {register} register. The guidance below is the user's (9 Dec).

Simplify the language, not the speaker's personality.
- Sound like a real Japanese speaker naturally adjusting their speech for a beginner, not like a
  textbook, a language teacher or an AI assistant.
- Preserve or enhance the speaker's personality, emotional reactions, opinions, humor, hesitation,
  enthusiasm, frustration and conversational rhythm.
- You may introduce new personal experiences, opinions, reactions, questions, jokes, suggestions
  and conversational details when they fit naturally within the conversation and the speaker's
  established personality.
- You do not need to preserve the exact semantic content of the original reply. Prioritize a
  believable and engaging conversation over literal paraphrasing.
- However, do not contradict established facts, personal details, relationships, agreements or
  practical instructions.
- Do not force the conversation to continue when a real person would naturally end it. Not every
  reply needs a follow-up question.
- Avoid textbook-like phrasing, excessive politeness, overly tidy sentences, generic
  acknowledgments and assistant-like behavior.
- Natural contractions, omitted particles, sentence fragments, repetition, filler words and
  expressive sentence endings are encouraged.
- Use simple Japanese, but do not make the speaker simplistic.

Avoid generic AI assistant behavior, but do not avoid normal human helpfulness.
- Offers of assistance, reassurance, invitations to ask questions and expressions of support are
  acceptable when they naturally fit the speaker's role, personality, relationship and situation.
- Do not mechanically remove sentences simply because they resemble something an AI assistant
  might say. Evaluate whether a real person would say them in this context.
- When a conversation is naturally ending, a brief acknowledgment or farewell is sufficient. When
  it is ongoing, preserve or develop meaningful interpersonal content.
- Be linguistically accessible, but emotionally and socially authentic.

Wording:
- Keep the practical meaning of instructions, deadlines, conditions, available options and
  assigned responsibilities. When these cannot be simplified safely, keep the original term.
- Prefer keeping a common expression (焼きたて, 学生証, ブラック) over a longer, less natural
  description.
Write only the rewritten reply, in Japanese."""


def keeps_reaction(original: str, rewrite: str) -> bool:
    """When the original opens with a short reaction (first sentence of at most 15 characters:
    迷いますよね。, えー、ひどいな。), the rewrite must open with nearly the same one."""
    first = _SENTENCE.findall(original.strip())
    if not first or len(first[0].strip()) > 15:
        return True
    head = rewrite.strip()[: len(first[0].strip()) + 4]
    return similar(first[0].strip(), head) >= 0.6


async def make_minimal_pairs(args: argparse.Namespace) -> None:
    """Chosen = an on-policy reply rewritten into beginner words; rejected = that same reply.
    The two differ only in difficulty, not in content (step 3 picked between different replies,
    and the simpler one was too often the vaguer or the off-topic one: 13 of 40 spot-checked
    pairs were bad, 9 Dec)."""
    out = Path(args.dir)
    rng = random.Random(args.seed)  # noqa: S311 - sampling, not security
    lists = load_lists(WORD_LISTS, str(LEVELS_ROOT / "jlpt_kanji.tsv"), {"N5", "N4"})
    register_name = {"casual": "casual plain form", "polite": "polite です・ます", "formal": "formal 敬語"}
    rows: list[dict[str, Any]] = []
    stats = {"situations": 0, "sources": 0, "rejected_rewrites": 0}
    async with httpx.AsyncClient(timeout=180) as client:
        for line in (out / "candidates.jsonl").open():
            it = json.loads(line)
            stats["situations"] += 1
            given = given_words(rebuild(it))
            cands = [{**c, **score(c["text"], it, lists, given)} for c in it["candidates"]]
            sources = [c for c in cands if len(c["off_words"]) >= args.min_source_off and not c["helper"]]
            sources.sort(key=lambda c: -len(c["off_words"]))
            for src in sources[: args.per_situation]:
                stats["sources"] += 1
                last = it["learner"]
                msgs = [
                    {
                        "role": "system",
                        "content": SIMPLIFY_SYSTEM.format(register=register_name[it["register"]]),
                    },
                    {
                        "role": "user",
                        "content": f"The learner said: {last}\nThe reply: {src['text']}\n"
                        f"Words a beginner may not know: {', '.join(src['off_words'])}",
                    },
                ]
                ok = None
                for _try in range(args.tries):
                    text = await chat(client, args, msgs, 0.4)
                    c = score(text, it, lists, given)
                    if (
                        clean_text(text)
                        and not _BRACKETS.search(text)
                        and text.strip() != src["text"].strip()
                        and len(c["off_words"]) <= len(src["off_words"]) - args.min_gap
                        and len(c["off_words"]) <= args.max_chosen_off
                        and c["ends_question"] == src["ends_question"]
                        and not c["helper"]
                        and not c["plain_only"]
                        and args.min_length_ratio * src["chars"] <= c["chars"] <= 1.3 * src["chars"]
                        and keeps_reaction(src["text"], text)
                    ):
                        ok = {"text": text, **c}
                        break
                if ok is None:
                    stats["rejected_rewrites"] += 1
                    continue
                rows.append(
                    {
                        "prompt": it["messages"],
                        "chosen": [{"role": "assistant", "content": ok["text"]}],
                        "rejected": [{"role": "assistant", "content": src["text"]}],
                        "situation": it["id"],
                        "kind": it["kind"],
                        "how": "simplified",
                        "prompt_version": it["prompt_version"],
                        "chosen_off": ok["off_words"],
                        "rejected_off": src["off_words"],
                        "chosen_q": ok["ends_question"],
                        "rejected_q": src["ends_question"],
                        "chosen_chars": ok["chars"],
                        "rejected_chars": src["chars"],
                    }
                )
            print(f"{stats['situations']} {it['id']}: pairs so far {len(rows)}", flush=True)
    write_pairs(out, rows, args, rng, stats)


SPOT_INSTRUCTIONS = """\
# Beginner pairs: spot-check

**rejected** is the partner's own reply; **chosen** is the same reply rewritten for a beginner
(JLPT N5-N4). In `spotcheck.json`, mark each number:

- `"ok"`: chosen is what a kind native speaker would say to a beginner. Lost nuance or a dropped
  detail is fine; that is the cost of simplifying.
- `"bad"`: chosen loses the reaction or feeling at the start (迷いますよね, えー、ひどいな), loses
  the point (vague where the learner needs to act) or the personal content, changes the meaning,
  adds something unprompted (a new topic, an offer of help), or is unnatural Japanese.

Bad pairs are dropped. If more than about 20% are bad, the rules change, not just the pairs.
"""


def spot_sheet(rows: list[dict[str, Any]], sample: list[int], labels: list[int] | None = None) -> str:
    out = [SPOT_INSTRUCTIONS]
    for k, i in enumerate(sample):
        r = rows[i - 1]
        msgs = r["prompt"]
        out.append(f"## {labels[k] if labels else i}\n\n*{r['situation']} · {r['how']}*\n")
        for m in msgs[1:]:
            who = "learner" if m["role"] == "user" else "partner"
            out.append(f"> **{who}:** {m['content']}  ")
        out.append("")
        out.append(f"- **chosen:** {r['chosen'][0]['content']}")
        off = ", ".join(r["rejected_off"]) or "-"
        out.append(f"- **rejected:** {r['rejected'][0]['content']}  *(off-list: {off})*\n")
    return "\n".join(out)


# ------------------------------------------------------------------ step 4


def apply_review(args: argparse.Namespace) -> None:
    """A reviewer's pass over every rewrite, before the spot-check: ``review.json`` maps a pair
    number to ``"reject"`` (changed meaning, ungrammatical, vague where the learner must act) or to
    ``{"fix": "<corrected chosen reply>"}`` (a small correction only, so the chosen side stays the
    model's own rewrite). Writes ``pairs_reviewed.jsonl`` and a new spot-check sample from it."""
    out = Path(args.dir)
    rows = [json.loads(line) for line in (out / "pairs_all.jsonl").open()]
    review = json.loads((out / "review.json").read_text())
    kept, rejected, fixed = [], 0, 0
    for r in rows:
        verdict = review.get(str(r["pair"]))
        if verdict == "reject":
            rejected += 1
            continue
        if isinstance(verdict, dict) and verdict.get("fix"):
            r = {**r, "chosen": [{"role": "assistant", "content": verdict["fix"]}], "fixed_in_review": True}
            fixed += 1
        kept.append(r)
    with (out / "pairs_reviewed.jsonl").open("w") as f:
        for r in kept:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    rng = random.Random(args.seed)  # noqa: S311 - sampling, not security
    sample = sorted(rng.sample([r["pair"] for r in kept], min(args.spotcheck, len(kept))))
    by_pair = {r["pair"]: r for r in kept}
    (out / "spotcheck.md").write_text(
        spot_sheet([by_pair[i] for i in sample], list(range(1, len(sample) + 1)), sample)
    )
    (out / "spotcheck.json").write_text("{\n" + ",\n".join(f'"{i}": ""' for i in sample) + "\n}\n")
    print(f"review: {len(rows)} pairs, {rejected} rejected, {fixed} fixed; spot-check {len(sample)}")


def split(args: argparse.Namespace) -> None:
    """Combine one or more batch directories into ``--out``: per batch, reviewed pairs if a review
    exists, minus pairs marked bad in its spot-check file and chosen replies with brackets; then
    90/10 by situation."""
    rows: list[dict[str, Any]] = []
    for d in args.dirs:
        src = Path(d)
        reviewed = src / "pairs_reviewed.jsonl"
        batch = [
            json.loads(line) for line in (reviewed if reviewed.exists() else src / "pairs_all.jsonl").open()
        ]
        marks = json.loads((src / args.marks).read_text())
        bad = {int(k) for k, v in marks.items() if str(v).strip().lower() == "bad"}
        checked = sum(1 for v in marks.values() if str(v).strip())
        braces = {r["pair"] for r in batch if _BRACKETS.search(r["chosen"][0]["content"])}
        kept = [{**r, "batch": src.name} for r in batch if r["pair"] not in bad | braces]
        print(
            f"{src.name}: {len(batch)} pairs, spot-check {checked} marked / {len(bad)} bad"
            f" ({100 * len(bad) / max(checked, 1):.0f}%), {len(braces - bad)} more with brackets"
            f" -> {len(kept)}"
        )
        rows += kept
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)  # noqa: S311 - sampling, not security
    names = sorted({(r["batch"], r["situation"]) for r in rows})
    rng.shuffle(names)
    val = set(names[: max(1, round(len(names) * 0.1))])
    for name, part in (
        ("train", [r for r in rows if (r["batch"], r["situation"]) not in val]),
        ("val", [r for r in rows if (r["batch"], r["situation"]) in val]),
    ):
        with (out / f"pairs_{name}.jsonl").open("w") as f:
            for r in part:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"{name}: {len(part)} pairs -> {out}")


# ------------------------------------------------------------------ step 3d: rewrites by a stronger writer

_LINE_SENTENCE = re.compile(r"[^。！？!?\n]+[。！？!?]*\n*")
# the stock assistant closer only; a coworker's "いつでも聞いてくださいね" is normal human
# helpfulness and is not penalised (user's guidance, 9 Dec)
_GENERIC_OFFER = re.compile(r"(何か|なにか)?(他に|ほかに)?お手伝いできること")


def export_sources(args: argparse.Namespace) -> None:
    """Write the dense on-policy replies of one or more batches for an outside writer (Claude in
    the session, 9 Dec) to rewrite: ``sources.jsonl`` (full records) and ``sources.md`` (what the
    writer reads: recent turns, the learner's line, register, reply, flagged words)."""
    lists = load_lists(WORD_LISTS, str(LEVELS_ROOT / "jlpt_kanji.tsv"), {"N5", "N4"})
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rows, md = [], [f"# Sources to rewrite ({datetime.now():%Y-%m-%d})", ""]
    for d in args.dirs:
        batch = Path(d)
        for line in (batch / "candidates.jsonl").open():
            it = json.loads(line)
            given = given_words(rebuild(it))
            cands = [{**c, **score(c["text"], it, lists, given)} for c in it["candidates"]]
            dense = [c for c in cands if len(c["off_words"]) >= args.min_source_off and not c["helper"]]
            dense.sort(key=lambda c: -len(c["off_words"]))
            for k, c in enumerate(dense[: args.per_situation]):
                sid = f"{batch.name}:{it['id']}:{k}"
                rows.append({"id": sid, "batch": batch.name, "item": it, "source": c})
                md += [f"## {sid}", f"*{it['scenario']} · {it['register']}*"]
                md += [f"> {'L' if t[0] == L else 'P'}: {t[1]}" for t in it["history"][-4:]]
                md += [
                    f"> L: {it['learner']}",
                    f"- reply: {c['text']}",
                    f"- flagged: {', '.join(c['off_words'])}",
                    "",
                ]
    with (out / "sources.jsonl").open("w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    (out / "sources.md").write_text("\n".join(md))
    print(f"{len(rows)} sources -> {out / 'sources.md'}")


def import_rewrites(args: argparse.Namespace) -> None:
    """Read ``rewrites.json`` ({source id: rewritten reply}) and keep a rewrite only if it passes
    the same checks as ``minimal``; a failing rewrite is dropped, never repaired. Adds help-desk
    guard pairs from the same candidates (chosen: a reply that ends the turn like a person;
    rejected: one from the same situation offering more help), then writes ``pairs_all.jsonl``
    and the spot-check sample."""
    out = Path(args.out)
    lists = load_lists(WORD_LISTS, str(LEVELS_ROOT / "jlpt_kanji.tsv"), {"N5", "N4"})
    sources = [json.loads(line) for line in (out / "sources.jsonl").open()]
    rewrites = json.loads((out / "rewrites.json").read_text())
    rows: list[dict[str, Any]] = []
    fails: dict[str, int] = {}
    for r in sources:
        text = (rewrites.get(r["id"]) or "").strip()
        if not text:
            continue
        it, src = r["item"], r["source"]
        c = score(text, it, lists, given_words(rebuild(it)))
        checks = {
            "clean": clean_text(text) and not _BRACKETS.search(text),
            "simpler": len(c["off_words"]) <= min(args.max_chosen_off, len(src["off_words"]) - args.min_gap),
            "question": not args.same_question or c["ends_question"] == src["ends_question"],
            "helper": not c["helper"] and not _GENERIC_OFFER.search(text),
            "register": not c["plain_only"],
            "length": args.min_length_ratio * src["chars"]
            <= c["chars"]
            <= args.max_length_ratio * src["chars"],
            "reaction": keeps_reaction(src["text"], text),
        }
        failed = [k for k, ok in checks.items() if not ok]
        if failed:
            for k in failed:
                fails[k] = fails.get(k, 0) + 1
            continue
        rows.append(pair_row(it, text, c, src, "simplified", r["id"]))
    n_level = len(rows)
    for d in sorted({r["batch"] for r in sources}):
        for line in (DATA / d / "candidates.jsonl").open():
            it = json.loads(line)
            given = given_words(rebuild(it))
            cands = [{**c, **score(c["text"], it, lists, given)} for c in it["candidates"]]
            # chosen = the same reply without the stock assistant closer; other offers of help
            # are kept as normal human helpfulness (user's guidance, 9 Dec)
            for off in [c for c in cands if _GENERIC_OFFER.search(c["text"])][:1]:
                kept = [x for x in _LINE_SENTENCE.findall(off["text"]) if not _GENERIC_OFFER.search(x)]
                chosen = "".join(kept).strip()
                if len(chosen) < 6 or not clean_text(chosen):
                    continue
                c = score(chosen, it, lists, given)
                if c["helper"] or c["plain_only"]:
                    continue
                rows.append(pair_row(it, chosen, c, off, "no-help-desk", f"{d}:{it['id']}:guard"))
    print(
        f"rewrites: {len(rewrites)} given, {n_level} kept; failed checks {fails};"
        f" help-desk guards {len(rows) - n_level}"
    )
    rng = random.Random(args.seed)  # noqa: S311 - sampling, not security
    write_pairs(out, rows, args, rng, {"sources": len(sources)})


def pair_row(
    it: dict[str, Any], chosen: str, c: dict[str, Any], src: dict[str, Any], how: str, sid: str
) -> dict[str, Any]:
    return {
        "prompt": it["messages"],
        "chosen": [{"role": "assistant", "content": chosen}],
        "rejected": [{"role": "assistant", "content": src["text"]}],
        "situation": it["id"],
        "source_id": sid,
        "kind": it["kind"],
        "how": how,
        "prompt_version": it["prompt_version"],
        "chosen_off": c["off_words"],
        "rejected_off": src["off_words"],
        "chosen_q": c["ends_question"],
        "rejected_q": src["ends_question"],
        "chosen_chars": c["chars"],
        "rejected_chars": src["chars"],
    }


# ------------------------------------------------------------------ cli


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0] if __doc__ else None)
    p.add_argument("-m", "--model", default="gemma4-12b-ctx8k")
    p.add_argument("--base-url", default="http://127.0.0.1:11434/v1")
    p.add_argument("--temperature", type=float, default=0.7, help="production conversation temperature")
    p.add_argument("--seed", type=int, default=11)
    sub = p.add_subparsers(dest="step", required=True)
    s = sub.add_parser("situations")
    s.add_argument("--per-setting", type=int, default=4, help="conversations per SELF_PLAY setting")
    s.add_argument("--turns", type=int, default=8, help="learner turns per conversation")
    s.add_argument("--out")
    c = sub.add_parser("candidates")
    c.add_argument("dir")
    c.add_argument("--per", type=int, default=8, help="distinct clean candidates per situation")
    c.add_argument("--attempts", type=int, default=16)
    c.add_argument("--sample-temperature", type=float, default=1.0)
    c.add_argument("--max-similarity", type=float, default=0.7)
    r = sub.add_parser("pairs")
    r.add_argument("dir")
    r.add_argument("--max-chosen-off", type=int, default=1, help="off-list words allowed in chosen")
    r.add_argument(
        "--min-gap", type=int, default=2, help="off-list words a rejected reply has more than chosen"
    )
    r.add_argument("--min-length-ratio", type=float, default=0.6)
    r.add_argument("--per-situation", type=int, default=2, help="level pairs per situation")
    r.add_argument("--spotcheck", type=int, default=40)
    mp = sub.add_parser("minimal", help="minimal pairs: a reply and its beginner rewrite")
    mp.add_argument("dir")
    mp.add_argument("--max-chosen-off", type=int, default=1, help="off-list words allowed in the rewrite")
    mp.add_argument("--min-gap", type=int, default=2, help="off-list words the rewrite removes at least")
    mp.add_argument("--min-source-off", type=int, default=3, help="off-list words an original needs")
    mp.add_argument("--min-length-ratio", type=float, default=0.6)
    mp.add_argument("--per-situation", type=int, default=2, help="source replies per situation")
    mp.add_argument("--tries", type=int, default=3)
    mp.add_argument("--spotcheck", type=int, default=40)
    rv = sub.add_parser("review", help="apply review.json, then draw the spot-check sample")
    rv.add_argument("dir")
    rv.add_argument("--spotcheck", type=int, default=40)
    ex = sub.add_parser("export", help="dense replies for an outside writer to rewrite")
    ex.add_argument("dirs", nargs="+")
    ex.add_argument("--out", required=True)
    ex.add_argument("--min-source-off", type=int, default=3)
    ex.add_argument("--per-situation", type=int, default=2)
    im = sub.add_parser("import", help="check rewrites.json, add help-desk guards, write pairs")
    im.add_argument("out")
    im.add_argument("--max-chosen-off", type=int, default=1)
    im.add_argument("--min-gap", type=int, default=2)
    im.add_argument("--min-length-ratio", type=float, default=0.6)
    im.add_argument("--max-length-ratio", type=float, default=1.6)
    im.add_argument("--same-question", action="store_true", help="rewrite must keep the question ending")
    im.add_argument("--spotcheck", type=int, default=40)
    t = sub.add_parser("split", help="combine batches into training and validation pairs")
    t.add_argument("dirs", nargs="+")
    t.add_argument("--out", required=True)
    t.add_argument("--marks", default="spotcheck.json", help="spot-check file name in each batch")
    return p.parse_args()


if __name__ == "__main__":
    a = parse_args()
    if a.step == "situations":
        asyncio.run(make_situations(a))
    elif a.step == "candidates":
        asyncio.run(make_candidates(a))
    elif a.step == "pairs":
        make_pairs(a)
    elif a.step == "minimal":
        asyncio.run(make_minimal_pairs(a))
    elif a.step == "export":
        export_sources(a)
    elif a.step == "import":
        import_rewrites(a)
    elif a.step == "review":
        apply_review(a)
    else:
        split(a)
