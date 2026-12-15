"""Retrieval eval for the partner's memory (ADR 041) against a real embedding service.

    uv run python scripts/eval_memory.py --base-url http://127.0.0.1:8097/v1 [--holdout] [--out FILE]

Embeds the bank in ``evals/memory_cases.json`` the way the app stores it (``exchange``: learner and
partner lines; ``learner``: the learner's line alone) and each query the way the app asks, and
scores them as the app does: similarity minus the query's baseline (``app.services.memory``).
Reports, for each form:
- recall@1, recall@3 and MRR over answerable queries (ranking alone);
- for margins from 0.03 to 0.08: answerable queries whose gold is recalled (in the top 3 and at
  least the margin above the baseline), unanswerable queries for which nothing is recalled
  (abstention), and the mean number of lines that would be given to the partner.

``--holdout`` uses ``evals/memory_cases_holdout.json`` instead, which was never used to choose the
margin. No language model is called; the cases are a draft, not native-reviewed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.providers.embeddings import OpenAICompatibleEmbeddingModel, Purpose, cosine
from app.services.memory import background_texts, baseline, exchange_text

EVALS = Path(__file__).resolve().parent.parent / "evals"
MARGINS = [0.03, 0.04, 0.045, 0.05, 0.055, 0.06, 0.07, 0.08]
K = 3


async def embed_all(
    model: OpenAICompatibleEmbeddingModel, texts: list[str], purpose: Purpose
) -> list[tuple[float, ...]]:
    out: list[tuple[float, ...]] = []
    for i in range(0, len(texts), 16):
        out += (await model.embed(texts[i : i + 16], purpose=purpose)).vectors
    return out


def evaluate(
    ids: list[str],
    vectors: list[tuple[float, ...]],
    background: list[tuple[float, ...]],
    queries: list[Any],
    qvecs: list[Any],
) -> dict[str, Any]:
    per_query = []
    for q, qv in zip(queries, qvecs, strict=True):
        base = baseline(qv, background)
        ranked = sorted(((cosine(qv, v) - base, i) for v, i in zip(vectors, ids, strict=True)), reverse=True)
        rank = next((n for n, (_, i) in enumerate(ranked, 1) if i in q["gold"]), None)
        per_query.append(
            {
                "id": q["id"],
                "kind": q["kind"],
                "rank": rank,
                "gold_margin": round(ranked[rank - 1][0], 4) if rank else None,
                "top3": [(round(m, 4), i) for m, i in ranked[:K]],
            }
        )
    answerable = [p for p in per_query if p["kind"] != "unanswerable"]
    unanswerable = [p for p in per_query if p["kind"] == "unanswerable"]
    sweep = []
    for t in MARGINS:
        recalled = sum(1 for p in answerable if p["rank"] and p["rank"] <= K and p["gold_margin"] >= t)
        abstained = sum(1 for p in unanswerable if p["top3"][0][0] < t)
        lines = [sum(1 for m, _ in p["top3"] if m >= t) for p in per_query]
        sweep.append(
            {
                "margin": t,
                "answerable_recalled": f"{recalled}/{len(answerable)}",
                "unanswerable_abstained": f"{abstained}/{len(unanswerable)}",
                "mean_lines_given": round(sum(lines) / len(lines), 2),
            }
        )
    ranks = [p["rank"] for p in answerable]
    return {
        "recall@1": f"{sum(1 for r in ranks if r == 1)}/{len(ranks)}",
        "recall@3": f"{sum(1 for r in ranks if r and r <= K)}/{len(ranks)}",
        "mrr": round(sum(1 / r for r in ranks if r) / len(ranks), 3),
        "margin_sweep": sweep,
        "per_query": per_query,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8097/v1")
    parser.add_argument("--model", default="multilingual-e5-small")
    parser.add_argument("--query-prefix", default="query: ")
    parser.add_argument("--passage-prefix", default="passage: ")
    parser.add_argument("--holdout", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    data = json.loads((EVALS / "memory_cases.json").read_text())
    queries = (
        json.loads((EVALS / "memory_cases_holdout.json").read_text())["queries"]
        if args.holdout
        else data["queries"]
    )
    model = OpenAICompatibleEmbeddingModel(
        base_url=args.base_url,
        model_id=args.model,
        api_key=None,
        timeout_seconds=30,
        query_prefix=args.query_prefix,
        passage_prefix=args.passage_prefix,
    )
    ids = [b["id"] for b in data["bank"]]
    qvecs = await embed_all(model, [q["text"] for q in queries], "query")
    result: dict[str, Any] = {"model": args.model, "queries": "holdout" if args.holdout else "dev", "k": K}
    for form, texts in (
        ("exchange", [exchange_text(b["learner"], b["partner"]) for b in data["bank"]]),
        ("learner", [b["learner"] for b in data["bank"]]),
    ):
        vectors = await embed_all(model, texts, "passage")
        background = await embed_all(model, background_texts(form), "passage")
        r = result[form] = evaluate(ids, vectors, background, queries, qvecs)
        print(f"\n== {form}: recall@1 {r['recall@1']}  recall@3 {r['recall@3']}  MRR {r['mrr']}")
        for s in r["margin_sweep"]:
            print(
                f"  margin {s['margin']:.3f}  recalled {s['answerable_recalled']:>6}"
                f"  abstained {s['unanswerable_abstained']:>4}  lines/reply {s['mean_lines_given']}"
            )
        for p in r["per_query"]:
            if p["kind"] == "unanswerable" or p["rank"] != 1:
                print(
                    f"  {p['id']:4} {p['kind']:22} rank {p['rank']}"
                    f"  margin {p['gold_margin']}  top {p['top3']}"
                )
    await model.aclose()
    if args.out:
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
