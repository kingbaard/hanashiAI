"""Generates evals/scenarios.json: 100 coherent, varied conversation scenarios for model
evaluation. Seeded, so the output is reproducible:

    python evals/generate_scenarios.py evals/scenarios.json
"""

import json
import random
import sys
from collections import Counter

rng = random.Random(20261204)  # noqa: S311 (test data, not security)

# setting -> (relationships that make sense there, target behaviours that make sense there)
SETTINGS = {
    "convenience_store": (
        ["stranger"],
        ["request_clarification", "make_request", "ask_for_help", "confirm_details", "apologize"],
    ),
    "restaurant": (
        ["stranger"],
        ["ask_for_recommendation", "make_request", "complain", "request_clarification", "confirm_details"],
    ),
    "cafe": (
        ["stranger", "friend", "coworker"],
        ["make_request", "small_talk", "make_plans", "express_opinion", "ask_for_recommendation"],
    ),
    "izakaya": (
        ["coworker", "boss", "friend", "stranger"],
        ["small_talk", "decline_politely", "express_opinion", "change_topic", "make_request"],
    ),
    "train_station": (
        ["stranger"],
        ["ask_for_help", "request_clarification", "confirm_details", "explain_problem"],
    ),
    "hotel_front_desk": (
        ["stranger"],
        ["complain", "make_request", "confirm_details", "explain_problem", "request_clarification"],
    ),
    "airport": (
        ["stranger"],
        ["explain_problem", "confirm_details", "ask_for_help", "request_clarification"],
    ),
    "pharmacy": (
        ["stranger"],
        ["explain_problem", "ask_for_recommendation", "request_clarification", "confirm_details"],
    ),
    "clinic": (["stranger"], ["explain_problem", "request_clarification", "confirm_details", "ask_for_help"]),
    "post_office": (
        ["stranger"],
        ["make_request", "request_clarification", "confirm_details", "ask_for_help"],
    ),
    "bank": (["stranger"], ["make_request", "request_clarification", "explain_problem", "confirm_details"]),
    "city_hall": (
        ["stranger"],
        ["ask_for_help", "request_clarification", "confirm_details", "explain_problem"],
    ),
    "real_estate_agency": (
        ["stranger"],
        [
            "negotiate",
            "ask_for_recommendation",
            "confirm_details",
            "decline_politely",
            "request_clarification",
        ],
    ),
    "electronics_store": (
        ["stranger"],
        ["ask_for_recommendation", "negotiate", "complain", "request_clarification"],
    ),
    "clothing_store": (["stranger"], ["ask_for_help", "make_request", "decline_politely", "express_opinion"]),
    "hair_salon": (
        ["stranger", "acquaintance"],
        ["make_request", "small_talk", "complain", "request_clarification"],
    ),
    "office": (
        ["coworker", "boss", "subordinate"],
        [
            "explain_problem",
            "apologize",
            "make_request",
            "decline_politely",
            "express_opinion",
            "interrupt_politely",
            "confirm_details",
        ],
    ),
    "university": (
        ["classmate", "teacher", "acquaintance"],
        ["ask_for_help", "make_plans", "request_clarification", "express_opinion", "apologize"],
    ),
    "part_time_job": (
        ["coworker", "boss"],
        ["apologize", "make_request", "request_clarification", "explain_problem", "decline_politely"],
    ),
    "friends_home": (
        ["friend", "close_friend"],
        ["small_talk", "make_plans", "express_opinion", "thank", "change_topic"],
    ),
    "host_family_home": (
        ["host_family"],
        ["thank", "apologize", "small_talk", "make_request", "explain_problem"],
    ),
    "apartment_building": (
        ["neighbor", "landlord"],
        ["complain", "apologize", "explain_problem", "small_talk", "make_request"],
    ),
    "taxi": (["stranger"], ["make_request", "confirm_details", "small_talk", "request_clarification"]),
    "tourist_information": (
        ["stranger"],
        ["ask_for_recommendation", "ask_for_help", "request_clarification", "confirm_details"],
    ),
    "phone_call": (
        ["stranger", "boss", "landlord", "friend"],
        ["make_request", "apologize", "make_plans", "request_clarification", "explain_problem"],
    ),
    "online_meeting": (
        ["coworker", "boss"],
        ["express_opinion", "interrupt_politely", "request_clarification", "explain_problem"],
    ),
    "park": (
        ["acquaintance", "neighbor", "stranger", "friend"],
        ["small_talk", "change_topic", "make_plans", "ask_for_help"],
    ),
    "gym": (
        ["acquaintance", "stranger"],
        ["ask_for_help", "small_talk", "request_clarification", "make_request"],
    ),
    "language_exchange_event": (
        ["stranger", "acquaintance"],
        ["small_talk", "express_opinion", "change_topic", "make_plans", "recover_from_misunderstanding"],
    ),
    "doctor_reception": (
        ["stranger"],
        ["make_request", "confirm_details", "explain_problem", "request_clarification"],
    ),
}
# relationship -> registers that fit it (first = most usual)
REGISTERS = {
    "stranger": ["polite", "polite", "formal"],
    "acquaintance": ["polite"],
    "friend": ["casual"],
    "close_friend": ["casual"],
    "coworker": ["polite", "casual"],
    "boss": ["formal", "polite"],
    "subordinate": ["casual", "polite"],
    "teacher": ["polite", "formal"],
    "classmate": ["casual", "polite"],
    "neighbor": ["polite"],
    "landlord": ["polite", "formal"],
    "host_family": ["casual", "polite"],
}
FORMAL_PLACES = {"bank", "city_hall", "hotel_front_desk", "real_estate_agency", "airport"}
LEVELS = ["N5", "N4", "N3", "N2", "N1"]
LEVEL_WEIGHTS = [2, 3, 3, 2, 1]
PERSONALITIES = [
    "reserved",
    "cheerful",
    "talkative",
    "blunt",
    "patient",
    "impatient",
    "formal",
    "playful",
    "curious",
    "shy",
    "warm",
    "sarcastic",
]
MOODS = [
    "tired",
    "neutral",
    "happy",
    "busy",
    "irritated",
    "relaxed",
    "excited",
    "worried",
    "distracted",
    "bored",
]
ERRORS = [
    "incorrect_vocabulary",
    "particle_error",
    "verb_conjugation",
    "wrong_register",
    "false_friend_loanword",
    "wasei_eigo",
    "unnatural_phrasing",
    "counter_error",
    "tense_error",
    "word_order",
    "keigo_misuse",
    "transitive_intransitive_confusion",
    "none",
]
BEHAVIOURS_ALWAYS = ["recover_from_misunderstanding"]  # possible anywhere


used_errors: Counter[str] = Counter()
used_behaviours: Counter[str] = Counter()


def balanced(options: list[str], used: Counter[str]) -> str:
    """Random, but favouring values used least so far (keeps every value represented)."""
    return rng.choices(options, [1 / (1 + used[o]) ** 2 for o in options])[0]


def pick_error(level: str, register: str) -> str:
    pool = [e for e in ERRORS if not (e == "keigo_misuse" and register == "casual")]
    if level in ("N5", "N4"):
        pool = [e for e in pool if e not in ("keigo_misuse",)] + [
            "particle_error",
            "verb_conjugation",
            "incorrect_vocabulary",
        ]
    else:
        pool += ["unnatural_phrasing", "false_friend_loanword", "wrong_register"] + (
            ["keigo_misuse"] if register != "casual" else []
        )
    return balanced(pool, used_errors)


def turns(level: str, behaviour: str) -> int:
    lo, hi = {"N5": (4, 6), "N4": (4, 8), "N3": (6, 10), "N2": (6, 12), "N1": (8, 12)}[level]
    if behaviour in ("negotiate", "complain", "explain_problem", "express_opinion"):
        lo = min(hi, lo + 2)
    return rng.choice(range(lo, hi + 1, 2))


settings = list(SETTINGS)
seen: set[tuple[str, ...]] = set()
out: list[dict[str, object]] = []
# Settings with several possible relationships come up more often, so the set is not dominated
# by service encounters with strangers (and casual speech gets enough cases).
social = [name for name, (rels, _) in SETTINGS.items() if rels != ["stranger"]]
service = [name for name in settings if name not in social]
order = social * 4 + service * 2 + rng.sample(settings, 12)
rng.shuffle(order)
for setting in order:
    if len(out) == 100:
        break
    for _ in range(50):
        rels, behaviours = SETTINGS[setting]
        relationship = rng.choice(rels)
        register = rng.choice(REGISTERS[relationship])
        if setting in FORMAL_PLACES and register == "polite" and rng.random() < 0.4:
            register = "formal"
        level = rng.choices(LEVELS, LEVEL_WEIGHTS)[0]
        if register == "formal" and level == "N5":
            level = "N4"
        behaviour = balanced(behaviours + BEHAVIOURS_ALWAYS, used_behaviours)
        s = {
            "setting": setting,
            "relationship": relationship,
            "learner_level": level,
            "partner_personality": rng.choice(PERSONALITIES),
            "partner_mood": rng.choice(MOODS),
            "learner_error": pick_error(level, register),
            "speech_register": register,
            "target_behavior": behaviour,
            "target_turns": turns(level, behaviour),
        }
        key = (setting, relationship, behaviour, str(s["learner_error"]))
        if key not in seen:
            seen.add(key)
            out.append({"id": f"sc{len(out) + 1:03d}", **s})
            used_errors[str(s["learner_error"])] += 1
            used_behaviours[behaviour] += 1
            break
if len(out) != 100:
    raise SystemExit(f"only {len(out)} unique scenarios")
json.dump(out, open(sys.argv[1], "w"), ensure_ascii=False, indent=2)
for k in [
    "setting",
    "relationship",
    "learner_level",
    "speech_register",
    "learner_error",
    "target_behavior",
    "partner_mood",
]:
    c = Counter(x[k] for x in out)
    print(f"{k}: {len(c)} values, min {min(c.values())} max {max(c.values())}")
print(Counter(x["target_turns"] for x in out))
