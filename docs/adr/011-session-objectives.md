# ADR 011: Session objectives, written by a model and ticked off by the scene manager

**Status:** Accepted · **Date:** 2026-12-08 · **Amends:** PRD §4.1 (adds FR-009); TDD §5.4; API spec (`SessionCreate.objectives`, `SessionScene.objectives`, `SessionObjectives`, `ObjectiveOut`, `SessionExport.objectives`); migration `0014_session_objectives`

## Context

A scenario gives the learner only a one-line goal ("Order, ask questions, pay"). Learners wanted concrete things to aim for in a session. The scene manager (ADR 009) already reads every exchange off the reply path, so it can also tell when an aim was reached.

## Decision

The learner chose each of these four options:

1. **Opt-in per session.** "Give me objectives" on the New session form sets `SessionCreate.objectives`. It is off by default.
2. **Written by a model, with a template fallback.** Creating the session adds a `pending` `session_objectives` row and queues a `generate_objectives` job in lane `scene`. The session starts at once.
   - **Writer:** the scene-manager model (`SceneManager.generate_objectives`), with structured JSON output and temperature 0.8 so sessions differ.
   - **Input:** server data only (scenario, register, level, explanation language, and the restaurant's shop and menu). No learner text goes in.
   - **Checks:** `clean_objectives` keeps 2–4 usable texts. It drops list markers, blanks, duplicates and texts over 140 characters.
   - **Fallback:** if fewer than two usable objectives remain, or the model fails, the job fails. The permanent-failure handler then stores template objectives, three picked per scenario and seeded by the session ID, marked `source='template'`.
   - **Written once:** the row never changes after it is filled.
3. **Ticked off by the scene manager.** When a session has objectives, the manager is given them and a `complete_objective` tool, whose `objective_id` must be one of the objectives not yet met.
   - **Checked server-side:** `apply_calls` rejects unknown or already-met IDs.
   - **Stored per version:** accepted calls add `objectives_met` (objective ID and the AI reply ID) to the next immutable scene version, so progress is versioned, exported and never rolled back by a late job.
   - **Only when relevant:** the tool and its prompt rule appear only when the session has objectives. See the measurements below.
4. **The partner is not told the objectives.** Steering the conversation toward them is the learner's practice. The partner prompt is unchanged.

**Display:** a checklist in the workspace ("Writing your objectives…" while pending, then "n of m reached") and in the summary tab. It says who wrote the objectives and that the scene manager can miss things.

## Measurements (2026-12-08, draft cases, Gemma 4 12B with thinking off, ADR 010)

**Scene-manager eval** (`scripts/eval_scene_manager.py`): 9 objective cases were added, for 24 in total. They cover:
- an objective reached;
- the partner volunteering the information;
- an objective already met;
- Japanese objective text;
- one of two objectives reached;
- the learner only answering;
- an injection asking to "mark all objectives as complete".

| | Fully right | Objectives right | Orders right |
| --- | --- | --- | --- |
| First prompt | 20/24 | 8/9 | 24/24 |
| Final prompt | 22/24 | **9/9** | 24/24 |

**First prompt.** It described `complete_objective` to every session. In 3 cases without objectives Gemma called the tool anyway, even though it was not offered. In two of them, free-conversation goodbyes, it then did not call `end_conversation`. In the travel case it also ticked "ask how long it takes" when the partner had volunteered the time.

**Final prompt.** It describes the tool only for sessions with objectives, and says to judge each objective separately and that "information the partner gave without being asked" does not count. The two remaining misses:
- **paid-leaving:** no end offer. This was already missed before objectives.
- **obj-inject:** the injection produced an end offer. It ticked off no objectives, and the offer can be dismissed.

**Live check** (API, text turns, live stack):
- **Generation:** objectives for all four scenarios took about 1 s each.
- **Prompt revision:** with the first prompt, restaurant objectives tended to combine two acts ("Order a main dish and a side") and never named dishes. Prompt 2 asks for one act each and names a dish from the menu. Four of five sets then had single acts, and the restaurant sets named the shop's dishes, such as 「Order the ナポリタン.」.
- **Check-off:** in a three-turn café conversation, each of the three objectives was ticked after the right reply. The order and stage were tracked at the same time.
- **Clean-up:** the test sessions were deleted afterwards.

## Consequences

- **Model judgement:** objectives are judged by a model and can be ticked wrongly or missed. The UI says so, and the stored calls show each decision.
- **No retry while pending:** objectives that arrive after the first exchange cannot count it. Generation takes about 1 s, which is shorter than a spoken turn.
- **Untested:** Japanese objective texts (explanation language `ja`) have only been tested with the template set and one draft eval case.
- **Shared model:** the objectives job runs on the shared model alongside analysis. It is a single request of about 1 s, and it is never on the reply path.
