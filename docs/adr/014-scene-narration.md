# ADR 014: The scene manager can make something happen

**Status:** Accepted (requested 2026-12-10) · **Date:** 2026-12-10 · **Amended by:** [ADR 024](024-partner-actions.md) (partner actions are not from the list), [ADR 025](025-scene-lines-in-english.md) (English for beginners) · **Amends:** ADR 009 (the manager "never speaks to the learner"); PRD §4.1 (adds FR-019); TDD §5.4; API spec (`SessionScene.narrations`, `NarrationOut`); prompts `narration-prompt-1` (new), `conversation-8`, `reply-analysis-prompt-6`

## Context

Nothing happens in a role-play except talk. The manager already reads every exchange and keeps
the scene, so it can also decide that it starts raining or that the waiter drops a spoon. That
gives the learner something unplanned to react to.

## Decision

1. **A separate request with its own tool, `narrate(text)`.** After recording the exchange, the
   same job may ask the manager for one line: what the partner's character does, or an outside
   event. The bookkeeping prompt is unchanged. The manager still does not talk *to* the learner.
2. **The app decides how often and what about; the model decides the wording and whether it
   fits.** The request is made only after `SCENE_NARRATION_MIN_REPLIES` AI replies (default 3,
   0 = off) since the start or the last line, and never once the partner has wrapped up. Each
   session deals ideas in its own order from a list per scenario (`app/domain/happenings.py`),
   so nothing repeats until the list is used up. The model may answer `nothing_happens`; the next
   reply then tries again.
3. **The learner is never narrated.** The prompt says so, and the server rejects text that
   mentions the learner or a customer (another customer is fine), contains dialogue or Latin
   letters, is longer than one short sentence, or repeats an earlier line. This is a word check:
   it cannot catch a sentence about the learner that does not name them.
4. **Never out of order.** If the learner has spoken again before the manager finishes, the line is
   dropped. A failed narration request is also only dropped. The record is stored either way.
5. **Shown, not spoken.** It is a centred line after the reply it followed, read by screen
   readers. It has furigana when the learner has that on (added 2026-12-10), but no word lookup yet.
6. **Both models are told.** The partner gets it as a system note at that point in the history.
   Reply analysis gets `just_happened`, so that reacting to the event is not marked as ignoring
   the partner; the rule is added only after a line.

## What was tried (Gemma 4 12B, the 24 scene cases, 2026-12-10)

| Version | Lines | What they were |
|---|---|---|
| `narrate` offered with the bookkeeping tools | 1 in 48 | also changed which objectives were judged right |
| Separate request, free choice | 14 of 24 | half were the waiter taking notes |
| Same, kind picked by the app, "something noticeable" | 13 of 24 twice | thunder and large pots |
| **Ideas dealt by the app** | 20 and 19 of 24 | varied: a cat, rain, a phone, a new poster |

The lines were read by the AI assistant that wrote the prompt, not by a native speaker. The
narration request took about 0.3 s. The record check stayed at 22 of 24.

## Consequences

- No migration: lines are part of the versioned scene state, so the export includes them.
- No added wait for replies. The manager's run is about 0.3 s longer when it asks
  for a line, which also delays the scene card by that much.
- A narrated event does not change the record: 「ラーメンが届く」 does not move the stage.
- The wording is model output, not reviewed by a native speaker.
- In 8 hand-written exchanges the partner reacted sensibly. Feedback accepted 3 of 4 reactions to
  an event (without the note, none). **Known miss:** reacting to the event instead of
  answering a direct question (「ご注文はお決まりですか」→「あ、猫がいますね。」) is still marked as not
  answering; a stricter rule did not change it.

## Revision 2026-12-14: events that fit the place, or none

**Why:** the learner found events "too random", sometimes against the setting or the talk. Each event
was the next idea dealt from the scenario's list, and the manager was told to use "a similar one" if
it could not happen, so it nearly always produced one: a dog barking in a spaceship cockpit, a
sweet-potato truck heard in a quiet library, wind and a truck during a worried talk about surgery.

**Change** (`narration-prompt-5`): the manager gets four of the scenario's ideas as *suggestions*
(`SceneManagerInput.ideas`, `happenings.next_ideas`) and the current setting. The event must be
possible exactly there; it uses a suggestion that fits, or writes a small one of its own that does.
It calls `nothing_happens` when the talk is sad, worried or serious, or ending. Frequency is
unchanged (`SCENE_NARRATION_MIN_REPLIES`, default 3). Storytelling has no events (ADR 036).

**Check** (Gemma 4 12B, 8 places × 2 seeds, read by hand; a scratch script, not a reviewed eval):

| | Fits the place and talk | Quiet, correctly (worried talk) | Quiet, though one could fit | Does not fit |
| --- | --- | --- | --- | --- |
| Before | 6 | 0 | 1 | 9 (8 if a phone in the hut counts) |
| After | 7 | 2 | 5 | 2 (1 if a phone in the hut counts) |

After: printer and flickering lights in an office at night, steam from a ramen kitchen, a station
clock, a phone ringing in a library; nothing during the talk about surgery. Still odd: a cat in the
library; a phone in a snowed-in hut is borderline. In unusual places (spaceship, karaoke room) the
model now mostly lets nothing happen rather than writing its own event, so events there are rarer.
An intermediate wording that also allowed "nothing would naturally happen" made it quiet in 14 of
16 cases, including the office and the station, and was not kept.

## Revision (2026-12-15): the time of day

**Problem.** In a session set after overtime (evening), the five o'clock chime was narrated. The
manager is shown the situation but nothing about time; it chose the chime in 10 of 30 runs of that
exact request (Gemma 4 12B, narration-prompt-6).

**Decision.** Ideas tied to a time of day say so in brackets ("the five o'clock chime … (only
around 5 p.m.)", sunshine and school trips "(daytime only)"). The prompt is unchanged: a rule about
the time of day, in two wordings, stopped the wrong events but made the manager call
nothing_happens in all 30 runs of that session, so events would have disappeared there.

**Result** (same request, 30 runs each): the chime 1 of 30 in each of two runs (was 10 of 30); an
event still in 14–20 of 30. Evening, late-night and morning test situations with the chime offered
first: no event at the wrong hour in 90 runs. The remaining chime was then removed from the
free-conversation ideas at the learner's request and replaced by one for any hour (a bicycle bell
rings close by).
