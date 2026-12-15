# ADR 036: Storytelling practice

**Status:** Accepted (requested 2026-12-14) · **Date:** 2026-12-14 · **PRD:** §2.1 (a fifth scenario), FR-019m · **Amends:** ADR 014 (no events in storytelling); API spec (`GET /story-prompts`, `GET /sessions/{id}/story`, `POST /sessions/{id}/story/again`, `SessionSetup.story`, `StoryReviewOut`); migration `0024_story_reviews`

## Context

The learner wanted to practise telling a story. They chose: the learner tells and the partner
listens; the session starts from their own topic, or from a random idea if they cannot think of one;
afterwards, their story told again naturally, storytelling tips, and the usual per-reply analysis.

## Decision

1. **A scenario, `storytelling`** ("Tell a story", casual or polite). The topic is
   `SessionSetup.story` (optional, any language), typed on the New session form, where "Give me an
   idea" picks one of 30 fixed ideas (`app/domain/story_prompts.py`, `GET /story-prompts`).
   Objectives are not offered.
2. **The partner listens** (`conversation-20`): a friend (`relationship` → friend) who reacts briefly
   and asks one short question at a time about what happened, who, where, how they felt and how it
   ended; never tells a story of their own, changes the topic or finishes it for them; helps when the
   learner is stuck. These rules come before the general "few questions, say something of your own"
   habits. The persona's own mood and aim for the day are left out. The topic is quoted as data.
3. **Nothing interrupts the story:** `Scenario.events=False`; the scene job asks for no outside event
   or partner action. `/scene` and `/do` still work if the learner asks.
4. **The story review**, when the session ends (job `review_story`, lane `analysis`, after the
   summary; table `story_reviews`): the analysis model (`story-review-prompt-2`) tells the story again
   as one natural spoken story at the learner's level and register, keeping their events, and gives up
   to four tips (connecting the parts, tense, order, detail, ending), each with a better way to say it.
   - **Checked:** a tip's quote must be found in one of the learner's current lines (spaces and width
     ignored), or the tip is left out and counted; a tip with no better way (praise) is left out. A
     review whose retelling has no Japanese is retried.
   - **Too short:** under 30 characters from the learner, no model call (`too_short`).
   - **Never stale unseen:** the review stores the lines it was written from; after an edit it is shown
     as out of date with "Review it again".
5. **Shown** in Conversation Analysis as "Your story": as told and told again side by side, then the
   tips, with who wrote it and that the retelling is one good version, not the only one.

## Live check (Gemma 4 12B, 2026-12-14)

Two stories of five learner lines (casual: lost in Kyoto; polite: first time skiing). The partner kept
to listening: short reactions and one question each time about the story (「え、うそ！京都で？どこらへん
で迷ったの？」, 「何回くらい転んだんですか。」), never a story of its own; no events. Reviews were ready
about 18 s after ending (behind the summary and study suggestions in the same lane). Retellings kept
the events and joined them (んだけど, その間, それで, そのあと). With prompt 1 one "tip" was praise; prompt 2
had none. Still seen: a tip suggesting a feeling the learner never mentioned (「びっくりしました」), which
the quote check cannot catch.

## Consequences

- The retelling and tips are model output and can be wrong; the UI says so, and quotes are verified.
- One more analysis call per storytelling session, off the reply path.
- Not done: storytelling-specific measures (length, connectors used) or a held-out eval set.
