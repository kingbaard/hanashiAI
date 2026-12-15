# ADR 039: Consequences of the learner's actions

**Status:** Accepted (requested 2026-12-15) · **Date:** 2026-12-15 · **PRD:** FR-019l, FR-019p ·
**Amends:** ADR 034 (`/do`: `act-prompt-5`), ADR 014 (events: `narration-prompt-6`), ADR 037 (the
partner's action path). No migration: threads live in the scene state JSON. No public API change.

## Context

Once `/do` allowed misdeeds (ADR 034, 2026-12-15 revision), the learner asked for more consequences:
"partners calling police, etc.". Before this ADR, a misdeed got one line and perhaps a spoken
reaction, and then the story forgot it.

## Decision

1. **Open threads.**
   - Any scene line may say what it sets in motion (`follows`, one short English sentence), for
     example "The owner will call the police."
   - The line can come from the `/do` referee (with `follows_if_fails` for the failure line), an
     event, or a partner action.
   - The scene keeps up to three open threads (`SceneState.threads`), oldest first. They are for
     the models only; the learner sees the lines.
2. **The partner acts on it at once.**
   - The referee sets `partner_responds` when the partner would notice and act right away.
   - `/do` then asks the scene manager what the partner does (`respond-prompt-2`), through the same
     path as `/poke` (ADR 037).
   - The answer is in proportion to the deed and to who they are:
     - only what they noticed;
     - a friend confronts the learner first;
     - staff or strangers may fetch the manager or call the police;
     - `no_action` is allowed.
   - The partner then speaks, told plainly who did what. The lines have no subject, so without
     that the partner took the learner's deed for an accident, or for its own.
   - If no response can be decided, the `/do` stands without one.
3. **Later events carry it on.**
   - With open threads, an event is due two replies after the oldest was opened (and not right
     after another event).
   - The event prompt carries the oldest thread on (the officers arrive) with `continues`, which
     closes it. It may open the next one (the officers want a word), and may not call
     `nothing_happens` while threads are open.
   - The partner's system prompt lists open threads, so they stay consistent.
4. **Robustness.** A bad `continues` number is ignored, and a thread never causes a refusal.

## Live check (Gemma 4 12B, 2026-12-15)

- **Ramen shop till.**
  - The line was 「レジからお金を奪って、逃げます。」, and the staff called the police
    (「店員さんが警察に電話します。」), saying 「警察に電話しましたよ」.
  - The next replies brought 「警察が来ました。」, then 「警察官がテーブルに近づきます。」.
  - The partner later said 「警察の人たちにちゃんと説明してくださいね」.
- **Proportion** (4 situations × 2, after `respond-prompt-2`):
  - A friend whose wallet was raided grabbed the learner's hand or looked suspicious. They never
    called the police.
  - A punch in the face drew 「痛っ！何すんだよ」 and once a grab and "why?".
  - Staff called the police over the till both times.
  - Staff called the manager or the police over a glass thrown at the wall. One of those two
    attempts was refused (409); I did not look into why.
- **Unnoticed.** A pickpocketing attempt on a train that went unnoticed had no response and no thread,
  which is correct.
- **Before `respond-prompt-2`.** A friend called the police over a failed, unnoticed attempt. Without
  naming who did what, the partner once read the deed as their own (「すみません、うっかり」).

## Consequences

- Misdeeds now change the story, but only as far as the model takes them.
  - Nothing tracks a criminal record or the partner's trust beyond the open threads and the
    conversation itself.
  - A thread may be carried on loosely: the police "arrived" and then "came to the door".
- A `/do` with a response costs up to two more scene-manager calls before the partner speaks.
- Tests: `tests/test_consequences.py` covers threads opening and closing, the outcome's own
  `follows`, prompts and notes, the response and a later event, and no response when unnoticed. It
  uses fakes.
