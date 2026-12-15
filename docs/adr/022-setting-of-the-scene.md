# ADR 022: The scene manager keeps where the characters are

**Status:** Accepted (requested 2026-12-10) · **Date:** 2026-12-10 · **Amended by:** [ADR 023](023-asking-before-going-somewhere.md) (asks before going; separate request; none in restaurants) · **Amends:** ADR 009 (only restaurants had a setting), ADR 017 (own scenes)

## Decision

1. **The scene has a `setting`:** a place for the learner and one for the partner, each a short Japanese name with
   an English gloss. They are usually the same; on a phone call they differ.
2. **Every session starts somewhere.** Restaurant: its shop. Travel and work: a place that fits the partner (hotel
   staff at the front desk). Free conversation: one of four everyday places, picked by session ID.
3. **In the learner's own scene** the manager reads the starting place from the description (job `locate_scene`,
   stored in scene version 0). Nothing waits for it. If no place is suggested, or it fails, the place stays unknown.
4. **Moves:** the manager has a new tool, `set_setting(who, place_ja, place_en)`, in the request it already makes
   after each reply. Plans, memories and places only talked about are not moves. The server accepts only
   short place names without quotes or sentence punctuation.
5. **The partner is told** where both are (`conversation-13`), so it can answer 「ここはどこ？」. Narrated
   events fit the place too. Like the order, the setting can lag one exchange.
6. **The sidebar shows "Setting"**, with furigana, above the learner's scene, objectives and menu.
7. A school as the place counts for the age limit of the close friend style (ADR 021).

## Test

Gemma 4 12B on llama-server, `scripts/eval_scene_manager.py`, one run, developer-written draft cases:

| Cases | Before | After |
|---|---|---|
| Earlier cases (orders, endings, objectives) fully right | 22 of 24 | 22 of 24 |
| New setting cases (6 moves, 7 without one) | – | 13 of 13 |

Without any known starting place the same prompt missed two orders and some objectives, which is one reason
every session now starts with one. Older sessions have none until the manager records a place.

## Revision 2026-12-14: a backdrop for the place

The robot now stands in front of a picture of where the partner is (`PlaceArt`). It is flat and
two-coloured like the scenario art, and hidden from screen readers.
- **Matching:** the place's English and Japanese names are matched against word lists for 17 kinds
  of place: space, hospital, library, shrine, station, train, café, restaurant, office, classroom,
  nightlife, home, beach, mountain, park, shop and street.
- **Order:** the most specific kind is tried first, so a hospital waiting room is a hospital. A
  shopping street (商店街) is a street, and a river path is a park.
- **No match:** a place that matches nothing, or is not known yet, keeps the scenario's art.

This is plain word matching, not a model call. An unusual name can match the wrong kind. The voice
picker, shown before the conversation starts, keeps the scenario's art.

## Consequences

- A partner described without any hint of a place ("We talk about politics") shows "Not known yet".
- Japanese place names outside the app's own list are written by the model and were not reviewed.

The same picture also sits faintly behind the transcript (22% opacity over a light wash of the
scenario colour). It is anchored to the bottom like a horizon and does not scroll with the turns.
Bubbles keep their own backgrounds. The low opacity is meant to keep text outside them readable
(checked by eye at 1280×720 in the light theme; contrast not measured). It shows in
ended sessions too.

A new place fades in over 0.6 s when the partner moves (not when the learner asks for reduced
motion). The session list shows each session's place as its picture: the partner's place in the
latest scene version (`place` on a session), else the scenario's art.
