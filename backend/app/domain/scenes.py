"""Scenes: the setting and running state of a role-play (ADR 009).

Product content (shop templates) plus the state the scene manager changes through tools. Every
change goes through ``apply_calls``, which checks it against the scene: items must be on the
menu, quantities are bounded, and the bill is computed here from menu prices, never by a model.

A scene is a fiction for practice. Template IDs and item IDs are stored in scene states, so they
must not be renamed; add new ones instead.
"""

from __future__ import annotations

import random
import re
import uuid
from dataclasses import dataclass
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

from app.domain.happenings import NarrationKind
from app.domain.objectives import Objective, ObjectiveMet
from app.domain.personas import persona_for
from app.domain.setup import SessionSetup

Stage = Literal["seated", "ordering", "eating", "paying", "leaving"]
STAGES: tuple[Stage, ...] = ("seated", "ordering", "eating", "paying", "leaving")
WrapUpReason = Literal["goodbye", "task_complete", "learner_requested"]
WRAP_UP_REASONS: tuple[WrapUpReason, ...] = ("goodbye", "task_complete", "learner_requested")
MAX_QUANTITY = 10
MAX_NARRATION_CHARS = 60
MAX_CALLS = 8  # per manager run; more is treated as a malfunction


# ------------------------------------------------------------------ templates


@dataclass(frozen=True)
class ItemTemplate:
    id: str
    name: str
    reading: str
    price: int  # yen, tax included
    category: Literal["main", "side", "drink", "dessert"]


@dataclass(frozen=True)
class ShopTemplate:
    id: str
    name: str
    reading: str
    shop_type: str  # how staff would describe the place, in Japanese
    en: str  # the kind of place, in English
    items: tuple[ItemTemplate, ...]
    mains: int  # how many main dishes a session's menu has
    others: int  # how many sides, drinks and desserts


RESTAURANT_SHOPS: tuple[ShopTemplate, ...] = (
    ShopTemplate(
        "ramen_ichiban",
        "らーめん一番",
        "らーめんいちばん",
        "ラーメン屋",
        "A ramen shop",
        (
            ItemTemplate("shoyu_ramen", "醤油ラーメン", "しょうゆラーメン", 800, "main"),
            ItemTemplate("miso_ramen", "味噌ラーメン", "みそラーメン", 850, "main"),
            ItemTemplate("tonkotsu_ramen", "豚骨ラーメン", "とんこつラーメン", 900, "main"),
            ItemTemplate("shio_ramen", "塩ラーメン", "しおラーメン", 800, "main"),
            ItemTemplate("tsukemen", "つけ麺", "つけめん", 950, "main"),
            ItemTemplate("gyoza", "餃子", "ぎょうざ", 400, "side"),
            ItemTemplate("rice", "ご飯", "ごはん", 150, "side"),
            ItemTemplate("ajitama", "味玉", "あじたま", 120, "side"),
            ItemTemplate("chahan", "チャーハン", "チャーハン", 500, "side"),
            ItemTemplate("beer", "生ビール", "なまビール", 550, "drink"),
            ItemTemplate("oolong", "ウーロン茶", "ウーロンちゃ", 250, "drink"),
        ),
        mains=3,
        others=4,
    ),
    ShopTemplate(
        "teishoku_hinata",
        "ひなた食堂",
        "ひなたしょくどう",
        "定食屋",
        "A set-meal restaurant",
        (
            ItemTemplate("karaage_teishoku", "唐揚げ定食", "からあげていしょく", 950, "main"),
            ItemTemplate("saba_teishoku", "さばの味噌煮定食", "さばのみそにていしょく", 1000, "main"),
            ItemTemplate("shogayaki_teishoku", "生姜焼き定食", "しょうがやきていしょく", 980, "main"),
            ItemTemplate("tonkatsu_teishoku", "とんかつ定食", "とんかつていしょく", 1100, "main"),
            ItemTemplate("oyakodon", "親子丼", "おやこどん", 850, "main"),
            ItemTemplate("miso_soup", "味噌汁", "みそしる", 150, "side"),
            ItemTemplate("hiyayakko", "冷奴", "ひややっこ", 250, "side"),
            ItemTemplate("natto", "納豆", "なっとう", 100, "side"),
            ItemTemplate("green_tea", "緑茶", "りょくちゃ", 0, "drink"),
            ItemTemplate("bottled_beer", "瓶ビール", "びんビール", 600, "drink"),
            ItemTemplate("warabimochi", "わらび餅", "わらびもち", 300, "dessert"),
        ),
        mains=3,
        others=4,
    ),
    ShopTemplate(
        "kissa_komorebi",
        "喫茶こもれび",
        "きっさこもれび",
        "喫茶店",
        "A traditional coffee shop",
        (
            ItemTemplate("napolitan", "ナポリタン", "ナポリタン", 900, "main"),
            ItemTemplate("curry_rice", "カレーライス", "カレーライス", 950, "main"),
            ItemTemplate("pizza_toast", "ピザトースト", "ピザトースト", 700, "main"),
            ItemTemplate("egg_sandwich", "たまごサンド", "たまごサンド", 650, "main"),
            ItemTemplate("blend_coffee", "ブレンドコーヒー", "ブレンドコーヒー", 500, "drink"),
            ItemTemplate("iced_coffee", "アイスコーヒー", "アイスコーヒー", 550, "drink"),
            ItemTemplate("cream_soda", "クリームソーダ", "クリームソーダ", 650, "drink"),
            ItemTemplate("pudding", "プリン", "プリン", 450, "dessert"),
            ItemTemplate("cheesecake", "チーズケーキ", "チーズケーキ", 500, "dessert"),
        ),
        mains=3,
        others=4,
    ),
)
SHOPS_BY_ID: dict[str, ShopTemplate] = {s.id: s for s in RESTAURANT_SHOPS}

# Where a session starts (ADR 022): by partner, because the place goes with who they are.
_START_PLACES: dict[str, tuple[str, str]] = {
    "tanaka": ("商店街", "A shopping street"),
    "kobayashi": ("駅の改札前", "By the station ticket gates"),
    "ishii": ("ホテルのフロント", "A hotel front desk"),
    "nakamura": ("駅前の通り", "The street outside a station"),
    "yamamoto": ("オフィス", "The office"),
    "suzuki": ("オフィス", "The office"),
    "kato": ("会議室", "A meeting room"),
    "hayashi": ("大学のラウンジ", "A university lounge"),
}
_FREE_PLACES: tuple[tuple[str, str], ...] = (
    ("カフェ", "A café"),
    ("公園のベンチ", "A park bench"),
    ("川沿いの道", "A path along the river"),
    ("駅前の広場", "The square outside a station"),
)


# ------------------------------------------------------------------ state


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class MenuItem(_Model):
    id: str
    name: str
    reading: str
    price: int = Field(ge=0)
    category: Literal["main", "side", "drink", "dessert"]


class OrderLine(_Model):
    item_id: str
    quantity: int = Field(ge=1, le=MAX_QUANTITY)


class RestaurantScene(_Model):
    kind: Literal["restaurant"] = "restaurant"
    template_id: str
    shop_name: str
    shop_reading: str
    shop_type: str
    menu: tuple[MenuItem, ...]
    order: tuple[OrderLine, ...] = ()
    stage: Stage = "seated"

    def item(self, item_id: str) -> MenuItem | None:
        return next((i for i in self.menu if i.id == item_id), None)

    def total(self) -> int:
        """The bill, from menu prices (never from a model)."""
        return sum(line.quantity * (self.item(line.item_id) or _FREE).price for line in self.order)


_FREE = MenuItem(id="", name="", reading="", price=0, category="side")


class WrapUp(_Model):
    """The manager judged the conversation finished after this AI reply. Only an offer: the
    learner decides whether to end the session."""

    reason: WrapUpReason
    after_turn_id: str


Feeling = Literal["neutral", "happy", "excited", "surprised", "sad", "embarrassed", "annoyed", "worried"]
FEELINGS: tuple[str, ...] = get_args(Feeling)


class PartnerFeeling(_Model):
    """How the partner feels after a reply, for the robot's face (ADR 030)."""

    feeling: Feeling
    after_turn_id: str
    prompt_version: str | None = None  # kept here: the row's prompt_version column is full


class Narration(_Model):
    """One line about something that happened after an AI reply: what the partner's character did,
    or an outside event. Shown to the learner as text and told to the partner."""

    kind: NarrationKind
    text: str
    after_turn_id: str
    en: str | None = None  # the same line in English, for beginners who choose it


class Thread(_Model):
    """Something still to come from what happened (ADR 039): "The owner called the police; officers
    will come." Opened by a line with ``follows``, carried on by a later event, closed by one with
    ``continues``. English, for the models only; the learner sees the lines."""

    text: str
    after_turn_id: str


MAX_THREADS = 3
MAX_THREAD_CHARS = 160


class Place(_Model):
    ja: str
    en: str


class Setting(_Model):
    """Where the two characters are (ADR 022). Usually together; None: not known."""

    learner: Place | None = None
    partner: Place | None = None

    @property
    def together(self) -> Place | None:
        here, there = self.learner, self.partner
        return here if here and there and here.ja == there.ja else None


class MoveOffer(_Model):
    """After this AI reply the two might be about to go somewhere (ADR 023). The learner decides;
    until then they stay where they are."""

    place: Place
    after_turn_id: str


class SceneState(_Model):
    restaurant: RestaurantScene | None = None
    setting: Setting | None = None
    wrap_up: WrapUp | None = None
    move_offer: MoveOffer | None = None  # unanswered
    # Where the learner last chose not to go, until they go anywhere.
    declined_move: Place | None = None
    narrations: tuple[Narration, ...] = ()
    # Objectives reached so far (ADR 011); the objectives themselves are stored per session.
    objectives_met: tuple[ObjectiveMet, ...] = ()
    feeling: PartnerFeeling | None = None  # ADR 030
    threads: tuple[Thread, ...] = ()  # consequences still to come, oldest first (ADR 039)

    def met_ids(self) -> set[str]:
        return {m.objective_id for m in self.objectives_met}


def needs_locating(scenario: str, setup: SessionSetup | None) -> bool:
    """Whether the starting place is in the learner's own words (ADR 017), for the manager to
    read. A restaurant session is always at its shop."""
    return scenario != "restaurant" and setup is not None and bool(setup.situation or setup.partner)


def _start_setting(scenario: str, session_id: uuid.UUID, setup: SessionSetup | None) -> Setting | None:
    if needs_locating(scenario, setup):
        return None
    rng = random.Random(session_id.int ^ 0x5E77)  # noqa: S311 - variety, not security
    place = _START_PLACES.get(persona_for(scenario, session_id, setup).id) or rng.choice(_FREE_PLACES)
    here = Place(ja=place[0], en=place[1])
    return Setting(learner=here, partner=here)


def new_scene(scenario: str, session_id: uuid.UUID, setup: SessionSetup | None = None) -> SceneState:
    """The starting scene of a session. Picks are seeded by the session ID, so a session's scene
    can be reproduced."""
    if scenario != "restaurant":
        return SceneState(setting=_start_setting(scenario, session_id, setup))
    rng = random.Random(session_id.int)  # noqa: S311 - variety, not security
    shop = rng.choice(RESTAURANT_SHOPS)
    mains = [i for i in shop.items if i.category == "main"]
    others = [i for i in shop.items if i.category != "main"]
    picked = set(rng.sample(mains, shop.mains) + rng.sample(others, shop.others))
    menu = tuple(
        MenuItem(id=i.id, name=i.name, reading=i.reading, price=i.price, category=i.category)
        for i in shop.items  # template order: mains first, as on a printed menu
        if i in picked
    )
    here = Place(ja=shop.name, en=shop.en)
    return SceneState(
        setting=Setting(learner=here, partner=here),
        restaurant=RestaurantScene(
            template_id=shop.id,
            shop_name=shop.name,
            shop_reading=shop.reading,
            shop_type=shop.shop_type,
            menu=menu,
        ),
    )


# ------------------------------------------------------------------ tools


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class AppliedCall:
    name: str
    arguments: dict[str, Any]
    ok: bool
    note: str = ""

    def as_json(self) -> dict[str, Any]:
        return {"name": self.name, "arguments": self.arguments, "ok": self.ok, "note": self.note}


def _fn(name: str, description: str, properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        },
    }


# The learner is never narrated: what they do, say or feel is theirs to decide.
_LEARNER_WORDS = re.compile("あなた|学習者|ユーザー|客")
_OTHER_CUSTOMERS = re.compile("(別の|他の|ほかの|隣の|となりの|新しい|次の)お?客")
_SPEECH_OR_FOREIGN = re.compile('[「」『』"*()（）A-Za-zＡ-Ｚａ-ｚ\\n]')
_JAPANESE = re.compile("[ぁ-んァ-ヶ一-龯]")


def narration_problem(state: SceneState, text: str, *, repeat_ok: bool = False) -> str | None:
    """Why a proposed narration is not shown, or None. The model proposes; this decides. An
    outcome of the learner's own action may repeat an earlier line (two tosses, both heads)."""
    if not _JAPANESE.search(text) or _SPEECH_OR_FOREIGN.search(text):
        return "not a plain Japanese sentence"
    if len(text) > MAX_NARRATION_CHARS or len(re.findall("[。！？]", text)) > 1:
        return "longer than one short sentence"
    if _LEARNER_WORDS.search(_OTHER_CUSTOMERS.sub("", text)):
        return "narrates the learner"
    if not repeat_ok and any(n.text == text for n in state.narrations):
        return "already narrated"
    return None


WHO = ("both", "learner", "partner")
_PLACE_JA = re.compile(r"[^\n「」『』\"。！？!?]{1,24}")
_PLACE_EN = re.compile(r"[ -!#-~À-ſ’]{2,48}")


def _place(args: dict[str, Any]) -> Place | None:
    """The place in a call, or None if it is not a short place name in both languages."""
    ja = str(args.get("place_ja") or "").strip().rstrip("。")
    en = str(args.get("place_en") or "").strip().rstrip(".")
    if not (_PLACE_JA.fullmatch(ja) and _JAPANESE.search(ja) and _PLACE_EN.fullmatch(en)):
        return None
    return Place(ja=ja, en=en[0].upper() + en[1:])


def setting_tool(description: str) -> dict[str, Any]:
    return _fn(
        "set_setting",
        description,
        {
            "how": {
                "type": "string",
                "enum": ["already_there", "agreed_to_go"],
                "description": "already_there: the words show them at the place. agreed_to_go: they"
                " said they would go (行きましょう, 行こう), nothing more.",
            },
            "who": {"type": "string", "enum": list(WHO), "description": "Whose place this is."},
            "place_ja": {"type": "string", "description": "The place, a short Japanese noun phrase."},
            "place_en": {"type": "string", "description": "The same place in a few English words."},
        },
        ["how", "who", "place_ja", "place_en"],
    )


def tracks_moves(state: SceneState) -> bool:
    """A restaurant visit stays in its shop: the staff cannot come along."""
    return state.restaurant is None


def move_tools() -> list[dict[str, Any]]:
    """The tools of the separate request about where the characters are (ADR 022, 023)."""
    return [
        setting_tool(
            "The characters, or one of them, are already somewhere other than current_setting says."
        ),
        _fn(
            "offer_move",
            "One of them suggested going somewhere together, and they are not there yet. The"
            " learner is then asked whether to go.",
            {
                "when": {
                    "type": "string",
                    "enum": ["now", "later"],
                    "description": "later: another day, the weekend, after something else, or someday.",
                },
                "place_ja": {"type": "string", "description": "The place, a short Japanese noun phrase."},
                "place_en": {"type": "string", "description": "The same place in a few English words."},
            },
            ["when", "place_ja", "place_en"],
        ),
        _fn("nobody_moves", "They stay where they are.", {}, []),
    ]


def locate_tools() -> list[dict[str, Any]]:
    """The tools for reading the starting place from the learner's own scene (ADR 022)."""
    return [
        _fn(
            "set_places",
            "State where each of the two is when the conversation starts.",
            {
                f"{who}_{lang}": {"type": "string", "description": text.format(who=who)}
                for who in ("learner", "partner")
                for lang, text in (
                    ("ja", "Where the {who} is: a short Japanese noun phrase."),
                    ("en", "The same place in a few English words."),
                )
            },
            ["learner_ja", "learner_en", "partner_ja", "partner_en"],
        ),
        _fn("place_unknown", "The description does not say or suggest any place.", {}, []),
    ]


def starting_calls(calls: tuple[ToolCall, ...]) -> tuple[ToolCall, ...]:
    """The manager's answer about the starting places, as calls ``apply_calls`` checks."""
    return tuple(
        ToolCall(
            "set_setting",
            {"who": who, "place_ja": c.arguments.get(f"{who}_ja"), "place_en": c.arguments.get(f"{who}_en")},
        )
        for c in calls[:1]
        if c.name == "set_places"
        for who in ("learner", "partner")
    )


def move_text(place: Place) -> str:
    """Shown in the conversation, and told to the partner, when the learner chose to go."""
    return f"{place.ja}に移動しました。"


def answer_move(state: SceneState, *, go: bool, narrate: bool) -> SceneState:
    """The learner's answer to the open offer. ``narrate``: say so after the reply it followed."""
    offer = state.move_offer
    if offer is None:
        return state
    if not go:
        return state.model_copy(update={"move_offer": None, "declined_move": offer.place})
    line = Narration(
        kind="move",
        text=move_text(offer.place),
        after_turn_id=offer.after_turn_id,
        en=move_english(offer.place),
    )
    return state.model_copy(
        update={
            "setting": Setting(learner=offer.place, partner=offer.place),
            "move_offer": None,
            "declined_move": None,
            "narrations": (*state.narrations, line) if narrate else state.narrations,
        }
    )


_EN = "The same line translated into plain English, adding nothing."
_LEARNER = re.compile(r"\bthe (?:learner|customer|user)\b", re.IGNORECASE)


def _english(raw: object) -> str | None:
    """The English version, or None if it is not one short English line."""
    text = _LEARNER.sub("you", " ".join(str(raw or "").split()))
    if not text or len(text) > 120 or not text.isascii() or not any(c.isalpha() for c in text):
        return None
    text = text[0].upper() + text[1:]
    return text if text[-1] in ".!?" else text + "."


def move_english(place: Place) -> str:
    return f"You went to {place.en}."


def _threads(threads: tuple[Thread, ...], args: dict[str, Any], reply_turn_id: str) -> tuple[Thread, ...]:
    """Open threads after a line: the one it ``continues`` (1 = oldest) is closed, and what it says
    ``follows`` is opened. Bad values are ignored: a thread is a hint, never a reason to refuse."""
    kept = list(threads)
    try:
        done = int(args.get("continues") or 0)
    except (TypeError, ValueError):
        done = 0
    if 1 <= done <= len(kept):
        del kept[done - 1]
    follows = args.get("follows")
    if isinstance(follows, str) and follows.strip():
        kept.append(Thread(text=follows.strip()[:MAX_THREAD_CHARS], after_turn_id=reply_turn_id))
    return tuple(kept[-MAX_THREADS:])


# What a line sets in motion (ADR 039): the referee, an event or the partner may open a thread.
FOLLOWS_PROPERTY: dict[str, Any] = {
    "follows": {
        "type": "string",
        "description": "Only if this sets something in motion that will happen later (someone calls "
        "the police, the manager is fetched, a friend storms off): what will follow, in one short "
        "English sentence. Omit otherwise.",
    }
}


def narration_tools() -> list[dict[str, Any]]:
    """The tools of the separate narration request (ADR 014)."""
    return [
        _fn(
            "narrate",
            "Show one short line about something that happens now.",
            {
                "text": {"type": "string", "description": "One short Japanese sentence."},
                "en": {"type": "string", "description": _EN},
                "continues": {
                    "type": "integer",
                    "description": "If this line carries on an open thread: its number in open_threads. "
                    "That thread is then closed.",
                },
                **FOLLOWS_PROPERTY,
            },
            ["text", "en"],
        ),
        _fn("nothing_happens", "An event would be out of place at this moment.", {}, []),
    ]


# An attempt that luck decides (ADR 034): the model writes both outcomes and its honest odds,
# without seeing the draw; the server chooses (``app.services.scenes.settle_luck``).
LUCK_PROPERTIES: dict[str, Any] = {
    "odds": {
        "type": "integer",
        "description": "Only for an attempt that luck decides (not a coin or dice): how many times in "
        "100 the one trying gets what they tried for, 1 to 99. Then text and en say they get it, "
        "text_if_fails and en_if_fails that they do not; which happens is decided for you.",
    },
    "text_if_fails": {"type": "string", "description": "With odds: the line if it fails."},
    "en_if_fails": {"type": "string", "description": "With odds: its English."},
    "follows_if_fails": {"type": "string", "description": "With odds: what follows if it fails."},
}


def act_tools() -> list[dict[str, Any]]:
    """The tools for the outcome of a learner's /do (ADR 034): as for a direction, and narrate may
    give both outcomes of an attempt that luck decides, with its odds."""
    tools = direction_tools()
    narrate = tools[0]["function"]
    narrate["description"] = "Show one short line: what the learner does and how it turns out."
    narrate["parameters"]["properties"] |= LUCK_PROPERTIES
    narrate["parameters"]["properties"] |= FOLLOWS_PROPERTY | {
        "partner_responds": {
            "type": "boolean",
            "description": "True if the partner would do something about this at once (it was done "
            "to them, their shop or their things, or in front of them and it is serious).",
        }
    }
    return tools


def direction_tools() -> list[dict[str, Any]]:
    """The tools of a learner's /scene direction (ADR 029)."""
    return [
        _fn(
            "narrate",
            "Show one short line about what now happens.",
            {
                "text": {"type": "string", "description": "One short Japanese sentence."},
                "en": {"type": "string", "description": _EN},
            },
            ["text", "en"],
        ),
        setting_tool("The direction takes them, or one of them, somewhere else now."),
        _fn(
            "cannot_do",
            "The direction cannot happen in this scene at all.",
            {"reason": {"type": "string", "description": "Why, in a few English words."}},
            ["reason"],
        ),
    ]


WHO_ACTS = ("partner", "second")


def action_tools(second: bool = False) -> list[dict[str, Any]]:
    """The tools of the separate request about what the partner does (ADR 024). With ``second``
    (a group scene, ADR 048), ``act`` also says which of the two does it."""
    who = (
        {
            "who": {
                "type": "string",
                "enum": list(WHO_ACTS),
                "description": "partner: partner_character does it; second: second_character does it.",
            }
        }
        if second
        else {}
    )
    return [
        _fn(
            "act",
            "Show what the partner visibly does while saying the reply.",
            {
                **who,
                "text": {
                    "type": "string",
                    "description": "The action: one short Japanese sentence without a subject.",
                },
                "en": {"type": "string", "description": _EN},
                **LUCK_PROPERTIES,
                **FOLLOWS_PROPERTY,
            },
            ["who", "text", "en"] if second else ["text", "en"],
        ),
        _fn("no_action", "The partner only talks.", {}, []),
    ]


_SUBJECT = re.compile("^(?:彼女?|相手|店員(?:さん)?|パートナー)[はが、]")


def _action_text(text: str, subject: str | None) -> str:
    """The action with who does it, as far as the learner knows them."""
    text = _SUBJECT.sub("", text.strip()).rstrip("。") + "。"
    if subject is None:
        return text
    return f"{subject}が{text.removeprefix(f'{subject}は').removeprefix(f'{subject}が')}"


def tool_schemas(state: SceneState, objectives: tuple[Objective, ...] = ()) -> list[dict[str, Any]]:
    """The tools offered to the manager for this scene (OpenAI function-tool format)."""
    tools = [
        _fn(
            "end_conversation",
            "The conversation is over: the learner said goodbye, finished the scenario's task "
            "and is leaving, or asked to stop. Thanking, ordering more or a pause is not an end.",
            {"reason": {"type": "string", "enum": list(WRAP_UP_REASONS)}},
            ["reason"],
        ),
        _fn("continue_conversation", "Nothing else to record; the conversation goes on.", {}, []),
    ]
    pending = [o.id for o in objectives if o.id not in state.met_ids()]
    if pending:
        tools.insert(
            0,
            _fn(
                "complete_objective",
                "The learner's own words in the latest exchange achieved this objective. The "
                "partner doing it, or the learner only starting it, does not count.",
                {"objective_id": {"type": "string", "enum": pending}},
                ["objective_id"],
            ),
        )
    scene = state.restaurant
    if scene is not None:
        ids = [i.id for i in scene.menu]
        quantity = {"type": "integer", "minimum": 1, "maximum": MAX_QUANTITY}
        tools[:0] = [
            _fn(
                "add_to_order",
                "The customer ordered a menu item and the staff accepted it.",
                {"item_id": {"type": "string", "enum": ids}, "quantity": quantity},
                ["item_id", "quantity"],
            ),
            _fn(
                "remove_from_order",
                "The customer cancelled an item they had ordered.",
                {"item_id": {"type": "string", "enum": ids}, "quantity": quantity},
                ["item_id", "quantity"],
            ),
            _fn(
                "set_stage",
                "The visit moved to another stage: seated (just arrived), ordering, eating "
                "(food served), paying (asked for the bill), leaving (paid, saying goodbye).",
                {"stage": {"type": "string", "enum": list(STAGES)}},
                ["stage"],
            ),
        ]
    return tools


def _quantity(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float) and float(value).is_integer() and 1 <= value <= MAX_QUANTITY:
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return _quantity(int(value.strip()))
    return None


def _apply_one(
    state: SceneState,
    call: ToolCall,
    reply_turn_id: str,
    objectives: tuple[Objective, ...],
    narration: NarrationKind | None,
    actor: str | None,
    repeat_ok: bool = False,
    asked: bool = False,
    second_actor: str | None = None,
) -> tuple[SceneState, AppliedCall]:
    args = call.arguments

    def rejected(note: str) -> tuple[SceneState, AppliedCall]:
        return state, AppliedCall(call.name, args, ok=False, note=note)

    def accepted(new: SceneState, note: str = "") -> tuple[SceneState, AppliedCall]:
        return new, AppliedCall(call.name, args, ok=True, note=note)

    if call.name in ("continue_conversation", "nothing_happens", "nobody_moves", "no_action", "cannot_do"):
        return accepted(state)
    if call.name == "end_conversation":
        reason = args.get("reason")
        if reason not in WRAP_UP_REASONS:
            return rejected("unknown reason")
        return accepted(
            state.model_copy(update={"wrap_up": WrapUp(reason=reason, after_turn_id=reply_turn_id)})
        )
    if call.name in ("narrate", "act"):
        text = str(args.get("text") or "").strip()
        if text and call.name == "act":
            # In a group scene the second partner may be the one acting (ADR 048).
            text = _action_text(text, second_actor if second_actor and args.get("who") == "second" else actor)
        if (narration == "character") != (call.name == "act"):
            return rejected("not asked for")
        # One line of the job's own per reply; the learner may ask for more (/scene, /do, /poke).
        if narration is None or (
            narration != "direction"
            and not asked
            and any(n.after_turn_id == reply_turn_id for n in state.narrations)
        ):
            return rejected("not now")
        problem = narration_problem(state, text, repeat_ok=repeat_ok)
        if problem:
            return rejected(problem)
        line = Narration(kind=narration, text=text, after_turn_id=reply_turn_id, en=_english(args.get("en")))
        threads = _threads(state.threads, args, reply_turn_id)
        return accepted(
            state.model_copy(update={"narrations": (*state.narrations, line), "threads": threads})
        )
    if call.name == "complete_objective":
        objective_id = str(args.get("objective_id", ""))
        if objective_id not in {o.id for o in objectives}:
            return rejected("no such objective")
        if objective_id in state.met_ids():
            return rejected("objective already met")
        met = ObjectiveMet(objective_id=objective_id, turn_id=reply_turn_id)
        return accepted(state.model_copy(update={"objectives_met": (*state.objectives_met, met)}))

    if call.name == "set_setting":
        who, place = args.get("who"), _place(args)
        if who not in WHO:
            return rejected("unknown person")
        if place is None:
            return rejected("not a short place name in Japanese and English")
        names = ("learner", "partner") if who == "both" else (who,)
        before = state.setting or Setting()
        if all((p := getattr(before, n)) is not None and p.ja == place.ja for n in names):
            return rejected("already there")
        setting = before.model_copy(update=dict.fromkeys(names, place))
        return accepted(
            state.model_copy(update={"setting": setting, "move_offer": None, "declined_move": None})
        )
    if call.name == "offer_move":
        place = _place(args)
        if place is None:
            return rejected("not a short place name in Japanese and English")
        if args.get("when") != "now":
            return rejected("not for now")
        if not tracks_moves(state) or state.wrap_up is not None:
            return rejected("not now")
        here = state.setting.together if state.setting else None
        if here is not None and here.ja == place.ja:
            return rejected("already there")
        offer = MoveOffer(place=place, after_turn_id=reply_turn_id)
        return accepted(state.model_copy(update={"move_offer": offer}))

    scene = state.restaurant
    if scene is None:
        return rejected("this scenario has no scene")
    if call.name == "set_stage":
        stage = args.get("stage")
        if stage not in STAGES:
            return rejected("unknown stage")
        return accepted(state.model_copy(update={"restaurant": scene.model_copy(update={"stage": stage})}))
    if call.name in ("add_to_order", "remove_from_order"):
        item = scene.item(str(args.get("item_id", "")))
        if item is None:
            return rejected("not on the menu")
        qty = _quantity(args.get("quantity", 1))
        if qty is None:
            return rejected(f"quantity must be 1-{MAX_QUANTITY}")
        lines = {line.item_id: line.quantity for line in scene.order}
        if call.name == "add_to_order":
            new_qty = lines.get(item.id, 0) + qty
            if new_qty > MAX_QUANTITY:
                return rejected(f"more than {MAX_QUANTITY} of one item")
            lines[item.id] = new_qty
        else:
            if item.id not in lines:
                return rejected("not in the order")
            lines[item.id] = max(0, lines[item.id] - qty)
        order = tuple(OrderLine(item_id=i, quantity=q) for i, q in lines.items() if q > 0)
        return accepted(state.model_copy(update={"restaurant": scene.model_copy(update={"order": order})}))
    return rejected("unknown tool")


def _ask_first(call: ToolCall) -> ToolCall:
    """Agreeing to go is not a move: the learner is asked first (ADR 023), unless they have just
    been asked and said yes in words."""
    args = call.arguments
    if call.name == "set_setting" and args.get("how") == "agreed_to_go" and args.get("who") == "both":
        return ToolCall("offer_move", {**args, "when": "now"})
    return call


def apply_calls(
    state: SceneState,
    calls: tuple[ToolCall, ...],
    *,
    reply_turn_id: str,
    objectives: tuple[Objective, ...] = (),
    narration: NarrationKind | None = None,
    actor: str | None = None,
    repeat_ok: bool = False,
    asked: bool = False,
    second_actor: str | None = None,
) -> tuple[SceneState, list[AppliedCall]]:
    """Apply the manager's calls for one exchange, checking each against the scene. Invalid calls
    are rejected and recorded, never applied. An offer to end or to go somewhere belongs to the
    reply it followed, so each run starts without one."""
    current = state.model_copy(update={"wrap_up": None, "move_offer": None})
    if state.move_offer is None:
        calls = tuple(_ask_first(c) for c in calls)
    applied: list[AppliedCall] = []
    for n, call in enumerate(calls):
        if n >= MAX_CALLS:
            applied.append(AppliedCall(call.name, call.arguments, ok=False, note="too many calls"))
            continue
        current, result = _apply_one(
            current, call, reply_turn_id, objectives, narration, actor, repeat_ok, asked, second_actor
        )
        applied.append(result)
    return current, applied
