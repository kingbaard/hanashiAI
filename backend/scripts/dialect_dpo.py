"""Preference pairs for a dialect adapter (ADR 007, served as in ADR 013): kansai or tsugaru.

    uv run python scripts/dialect_dpo.py export --style kansai --out <dir> ../.data/dpo/<batch>...
    (write <dir>/rewrites.json: {"<number>": "<the reply in the dialect>"})
    uv run python scripts/dialect_dpo.py import --style kansai <dir>

``export`` takes stored situations, turns the partner's earlier lines into dialect with the base
model, and records the base model's own reply under the app's prompt for the style. That reply is the
rejected side; the rewrite, which keeps its content, is the chosen side. Quick demo data: written
by an AI assistant, not reviewed by a speaker of either dialect.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from partner_dpo import clean, rebuild

from app.prompts.conversation import PROMPT_VERSION, build_messages

STYLES = {"kansai": "大阪の人が話す自然な関西弁", "tsugaru": "青森県津軽地方の人が話す津軽弁"}
TO_DIALECT = (
    "次の台詞を、{dialect}に書き換えてください。内容と長さは変えないでください。"
    "書き換えた台詞だけを答えてください。"
)


async def _chat(client: httpx.AsyncClient, model: str, messages: list[dict[str, str]], t: float) -> str:
    # No "lora": tools/llama-server/serve.sh makes "off" the server's default.
    body = {
        "model": model,
        "messages": messages,
        "temperature": t,
        "max_tokens": 300,
        "reasoning_effort": "none",
    }
    r = await client.post("chat/completions", json=body)
    r.raise_for_status()
    return str(r.json()["choices"][0]["message"]["content"]).strip()


async def export(args: argparse.Namespace) -> list[dict[str, Any]]:
    rng = random.Random(args.seed)  # noqa: S311
    pool: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for d in args.dirs:
        for line in (Path(d) / "situations.jsonl").open(encoding="utf-8"):
            s = json.loads(line)
            if s["register"] in ("casual", "polite") and len(s["history"]) <= 6:
                pool.setdefault((s["scenario"], s["register"]), []).append(s)
    for group in pool.values():
        rng.shuffle(group)
    chosen: list[dict[str, Any]] = []
    while len(chosen) < args.count and any(pool.values()):
        for group in pool.values():  # one from each setting in turn
            if group and len(chosen) < args.count:
                chosen.append(group.pop())
    rows = []
    async with httpx.AsyncClient(base_url=args.base_url.rstrip("/") + "/", timeout=60) as client:
        for n, s in enumerate(chosen):
            history = []
            for speaker, text in s["history"]:
                if speaker == "assistant":
                    ask = [
                        {
                            "role": "user",
                            "content": f"{TO_DIALECT.format(dialect=STYLES[args.style])}\n\n{text}",
                        }
                    ]
                    text = await _chat(client, args.model, ask, 0.3)
                history.append((speaker, text))
            s = {**s, "history": history, "level": ("beginner", "intermediate", "advanced")[n % 3]}
            context = rebuild(s).model_copy(update={"speaking_style": args.style})
            prompt = build_messages(context)
            reply = await _chat(client, args.model, prompt, 0.7)
            before = history[-1][1] if history else ""
            rows.append({"n": n, "prompt": prompt, "reply": reply, "scenario": s["scenario"]})
            print(f"{n}\t{s['scenario'][:4]}/{s['register'][:3]}\tP:{before}\tL:{s['learner']}\tR:{reply!r}")
    return rows


def run_export(args: argparse.Namespace) -> None:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = asyncio.run(export(args))
    (out / "sources.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )


def import_rewrites(args: argparse.Namespace) -> None:
    out = Path(args.dir)
    rewrites = json.loads((out / "rewrites.json").read_text(encoding="utf-8"))
    rows = []
    for line in (out / "sources.jsonl").open(encoding="utf-8"):
        s = json.loads(line)
        text = rewrites.get(str(s["n"]))
        if not text or text == s["reply"]:
            continue
        if not clean(text):
            raise SystemExit(f"{s['n']}: not a clean reply: {text}")
        rows.append(
            {
                "pair": s["n"],
                "prompt": s["prompt"],
                "chosen": [{"role": "assistant", "content": text}],
                "rejected": [{"role": "assistant", "content": s["reply"]}],
                "kind": args.style,
                "prompt_version": PROMPT_VERSION,
            }
        )
    random.Random(args.seed).shuffle(rows)  # noqa: S311
    for name, part in (("val", rows[: args.val]), ("train", rows[args.val :])):
        (out / f"pairs_{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in part), encoding="utf-8"
        )
        print(name, len(part))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seed", type=int, default=5)
    sub = p.add_subparsers(required=True)
    e = sub.add_parser("export")
    e.add_argument("--style", choices=STYLES, required=True)
    e.add_argument("dirs", nargs="+")
    e.add_argument("--out", required=True)
    e.add_argument("--count", type=int, default=110)
    e.add_argument("--base-url", default="http://127.0.0.1:8095/v1")
    e.add_argument("-m", "--model", default="gemma4-12b")
    e.set_defaults(run=run_export)
    i = sub.add_parser("import")
    i.add_argument("--style", choices=STYLES, required=True)
    i.add_argument("dir")
    i.add_argument("--val", type=int, default=10)
    i.set_defaults(run=import_rewrites)
    args = p.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
