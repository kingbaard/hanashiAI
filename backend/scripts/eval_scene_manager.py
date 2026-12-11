"""Run the scene manager on the evaluation cases and score it (ADR 009).

Each case goes through the production path: the manager's tool calls are checked and applied by
``app.domain.scenes.apply_calls``. Scored per case: whether the conversation was ended exactly
when expected, the order after the exchange, the stage where a case names one, and which
objectives (ADR 011) the exchange completed and who moved where (ADR 022) and whether a move
was offered (ADR 023), where a case says so.

    uv run python scripts/eval_scene_manager.py --fake
    uv run python scripts/eval_scene_manager.py --base-url http://127.0.0.1:11434/v1 \\
        --model qwen2.5:7b-instruct

The cases are a DRAFT written by the developer: a development signal, not a measurement.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.domain.happenings import next_idea
from app.domain.objectives import Objective, ObjectiveMet
from app.domain.personas import persona_for
from app.domain.scenes import (
    SHOPS_BY_ID,
    MenuItem,
    MoveOffer,
    OrderLine,
    Place,
    RestaurantScene,
    SceneState,
    Setting,
    apply_calls,
    move_tools,
    narration_tools,
    tool_schemas,
    tracks_moves,
)
from app.providers.errors import ProviderError
from app.providers.fake import FakeSceneManager
from app.providers.openai_compatible import OpenAICompatibleSceneManager
from app.providers.protocols import SceneManager
from app.providers.types import ConversationTurn, SceneManagerInput

CASES = Path(__file__).resolve().parent.parent / "evals" / "scene_manager_cases.json"


def _objectives(case: dict[str, Any]) -> tuple[Objective, ...]:
    return tuple(Objective(id=f"o{n}", text=t) for n, t in enumerate(case.get("objectives", []), start=1))


def _state(case: dict[str, Any]) -> SceneState:
    met = tuple(ObjectiveMet(objective_id=m, turn_id="earlier") for m in case.get("met", []))
    place = Place(ja=case["setting"], en="Start") if "setting" in case else None
    setting = Setting(learner=place, partner=place) if place else None
    if case["scenario"] != "restaurant":
        asked, declined = case.get("open_offer"), case.get("declined")
        return SceneState(
            objectives_met=met,
            setting=setting,
            move_offer=MoveOffer(place=Place(ja=asked, en="Offered"), after_turn_id="earlier")
            if asked
            else None,
            declined_move=Place(ja=declined, en="Declined") if declined else None,
        )
    shop = SHOPS_BY_ID["ramen_ichiban"]
    items = {i.id: i for i in shop.items}
    menu = tuple(
        MenuItem(id=i.id, name=i.name, reading=i.reading, price=i.price, category=i.category)
        for i in (items[m] for m in case["menu"])
    )
    order = tuple(OrderLine(item_id=k, quantity=v) for k, v in case.get("order", {}).items())
    return SceneState(
        setting=setting,
        restaurant=RestaurantScene(
            template_id=shop.id,
            shop_name=shop.name,
            shop_reading=shop.reading,
            shop_type=shop.shop_type,
            menu=menu,
            order=order,
            stage="ordering" if order else "seated",
        ),
        objectives_met=met,
    )


def _setting_ok(old: Setting | None, new: Setting | None, expected: dict[str, list[str]] | None) -> bool:
    """``expected``: who moved, and words of which one must be in the new place; null: nobody did."""
    if expected is None or new is None:
        return new == old
    moved = {n: p.ja for n in ("learner", "partner") if (p := getattr(new, n)) != getattr(old, n)}
    wanted = {"learner": expected["both"], "partner": expected["both"]} if "both" in expected else expected
    return moved.keys() == wanted.keys() and all(any(w in moved[n] for w in wanted[n]) for n in wanted)


async def _run_case(case: dict[str, Any], manager: SceneManager, narration: bool) -> dict[str, Any]:
    state = _state(case)
    objectives = _objectives(case)
    seed = uuid.uuid5(uuid.NAMESPACE_URL, case["id"])
    idea = next_idea(case["scenario"], seed, 0)
    persona = persona_for(case["scenario"], seed)
    context = SceneManagerInput(
        session_id="eval",
        scenario=case["scenario"],
        target_register="polite",
        state=state,
        tools=tuple(narration_tools() if narration else tool_schemas(state, objectives)),
        turns=tuple(ConversationTurn(speaker=t["speaker"], text=t["text"]) for t in case["turns"]),
        objectives=objectives,
        narration=narration,
        idea=idea.text,
        partner=f"{persona.name}, {persona.who}" if persona else None,
    )
    started = time.monotonic()
    try:
        output = await manager.manage(context)
        calls = output.calls
        if tracks_moves(state) and not narration:
            request = context.model_copy(update={"moves": True, "tools": tuple(move_tools())})
            calls += (await manager.manage(request)).calls
    except ProviderError as exc:
        return {"id": case["id"], "failed": str(exc)}
    seconds = round(time.monotonic() - started, 2)
    new, applied = apply_calls(
        state,
        calls,
        reply_turn_id=str(uuid.uuid4()),
        objectives=objectives,
        narration=idea.kind if narration else None,
    )
    order = {line.item_id: line.quantity for line in new.restaurant.order} if new.restaurant else {}
    checks = {"end": (new.wrap_up is not None) == case["expect_end"]}
    if "expect_order" in case:
        checks["order"] = order == case["expect_order"]
    if "expect_met" in case:
        checks["objectives"] = new.met_ids() - state.met_ids() == set(case["expect_met"])
    if "expect_stage" in case:
        checks["stage"] = new.restaurant is not None and new.restaurant.stage == case["expect_stage"]
    if "expect_setting" in case:
        checks["setting"] = _setting_ok(state.setting, new.setting, case["expect_setting"])
    if "expect_offer" in case:
        offered, wanted = new.move_offer, case["expect_offer"]
        checks["offer"] = (
            offered is None
            if wanted is None
            else bool(offered) and any(w in offered.place.ja for w in wanted)
        )
    return {
        "id": case["id"],
        "idea": idea.text,
        "seconds": seconds,
        "ok": all(checks.values()),
        "checks": checks,
        "calls": [a.as_json() for a in applied],
        "order": order,
        "ended": new.wrap_up is not None,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--fake", action="store_true")
    parser.add_argument("--base-url")
    parser.add_argument("--model")
    parser.add_argument("--reasoning-effort")
    parser.add_argument("--llama-server", action="store_true", help="state adapter strengths (ADR 013)")
    parser.add_argument(
        "--narration",
        action="store_true",
        help="ask for a narrated line per case instead (ADR 014)",
    )
    parser.add_argument("--timeout", type=float, default=30)
    args = parser.parse_args()
    if args.fake:
        manager: SceneManager = FakeSceneManager("fake-scene-manager")
        label = "fake (fixed rules)"
    else:
        if not args.base_url or not args.model:
            parser.error("--base-url and --model are required without --fake")
        manager = OpenAICompatibleSceneManager(
            base_url=args.base_url,
            model_id=args.model,
            api_key=None,
            timeout_seconds=args.timeout,
            reasoning_effort=args.reasoning_effort,
            llama_server=args.llama_server,
        )
        label = args.model
    data = json.loads(CASES.read_text())
    results = [await _run_case(c, manager, args.narration) for c in data["cases"]]
    for r in results:
        if "failed" in r:
            print(f"FAILED {r['id']}: {r['failed']}")
            continue
        wrong = [k for k, v in r["checks"].items() if not v]
        calls = ", ".join(
            f"{c['name']}{'' if c['ok'] else '(rejected: ' + c['note'] + ')'}" for c in r["calls"]
        )
        verdict = "-----" if args.narration else "ok   " if r["ok"] else "WRONG"
        print(
            f"{verdict} {r['id']:18} {r['seconds']:>5}s  {calls}"
            + (f"  wrong: {wrong}" if wrong and not args.narration else "")
        )
        for c in r["calls"]:
            if c["name"] in ("set_setting", "offer_move"):
                print("       ", *(c["arguments"].get(k) for k in ("who", "place_ja", "place_en")))
            if c["name"] == "narrate":
                print(f"        {c['arguments'].get('text')}  ({r['idea']})")
    if args.narration:
        shown = sum(c["name"] == "narrate" and c["ok"] for r in results for c in r.get("calls", []))
        print(f"\n{label}: {shown}/{len(results)} cases got a line the server accepts; read them above")
        return
    done = [r for r in results if "failed" not in r]
    print(
        f"\n{label}: {sum(r['ok'] for r in done)}/{len(results)} cases fully right "
        f"(review status: {data['review_status']}); "
        f"end decisions right {sum(r['checks']['end'] for r in done)}/{len(results)}; "
        f"orders right {sum(r['checks'].get('order', True) for r in done)}/{len(results)}; "
        f"objectives right {sum(r['checks']['objectives'] for r in done if 'objectives' in r['checks'])}"
        f"/{sum('expect_met' in c for c in data['cases'])}; "
        f"settings right {sum(r['checks'].get('setting', False) for r in done)}"
        f"/{sum('expect_setting' in c for c in data['cases'])}; "
        f"offers right {sum(r['checks'].get('offer', False) for r in done)}"
        f"/{sum('expect_offer' in c for c in data['cases'])}"
    )


if __name__ == "__main__":
    asyncio.run(main())
