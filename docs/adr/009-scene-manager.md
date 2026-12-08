# ADR 009: Scene manager: a model that keeps the role-play's setting and ends conversations

**Status:** Accepted; model now Gemma 4 12B per [ADR 010](010-gemma4-single-local-model.md) · **Date:** 2026-12-07 · **Amends:** PRD §4.1 (adds FR-007, FR-008); TDD §2 (model roles), §4 (`scene_states`), §5.4 (new); AGENTS.md (adapter list); API spec (`GET /sessions/{id}/scene`, `SessionScene`, `SessionExport.scene_versions`)

## Context

The AI partner only knew a role and a goal ("staff at a restaurant… order, ask questions,
pay"). With no menu, prices or record of the order, the 7B conversation model invented details
and lost track of them. In one session the waiter asked the customer 「何種類のラーメンがありますか」.
There was also no way for the conversation to end: after paying and saying goodbye, the
learner had to find the End session button.

The first idea was an `end_conversation` tool on the reply request. A probe on the local
`qwen2.5:7b-instruct` (2026-12-07, 8 hand-written exchanges, two runs each) showed:
- With the tool in a Japanese system prompt, the model wrote the call as reply text
  (`end_conversation {"reason": ...}`), which would have been spoken.
- With an English tool prompt, it used the tool channel, but it also ended the conversation in
  the middle of ordering, and the Japanese got worse (「…Portsmouth, Nh」, 「直火でresizing后的中文」).
  Ollama's template adds an English tool-use block to the system prompt, and a small model has to
  play a role in Japanese and manage the conversation in the same output.

The same model used *only* to choose tools, on a separate request, got 7 of 8 end decisions
right in about 0.4 s. The one miss was a learner telling it to end the conversation.

## Decision

1. **A fifth model role, `scene_manager`,** behind a `SceneManager` interface. It is configured
   like the other roles (`SCENE_MANAGER_PROVIDER`, `_MODEL`, `_BASE_URL`, …), with a fake
   implementation (fixed rules) for tests and an OpenAI-compatible adapter that sends function
   tools. The manager never speaks to the learner; it answers only with tool calls. The
   conversation request is unchanged and gets no tools.
2. **Off the reply path.** After each completed AI reply (including interrupted ones, using
   only what was heard), a `manage_scene` job runs in its own `scene` lane (concurrency 1), so it
   never waits behind analysis. The scene is therefore at most one exchange behind the
   conversation. The partner also sees that latest exchange in its history.
3. **Scenes from templates with random picks.** A restaurant session starts with a scene
   (version 0): one of three shop templates (ramen shop, 定食屋, 喫茶店), with menu items
   picked at random from it, seeded by the session ID. Other scenarios have no setting for now
   and get only the end tools. Template and item IDs are stored, so they are never renamed.
4. **Tools are checked and applied by the server** (`app/domain/scenes.py`):
   `add_to_order` and `remove_from_order` (menu items only, 1–10 of each), `set_stage`
   (seated, ordering, eating, paying, leaving), `end_conversation(reason)` and
   `continue_conversation`. Invalid calls are rejected and recorded, never applied. **The bill
   is computed by the server from menu prices**, never by a model.
5. **Versioned, immutable history.** Each manager run stores a new `scene_states` row: the
   resulting state, the calls with whether each was accepted, and the manager's provider, model
   and prompt version. A run is stored only if no version exists yet for that reply or a later
   one, so a late retry never rolls the scene back. Export includes every version.
6. **The partner gets the scene as facts** (conversation-6): the shop, the menu with prices,
   the recorded order with its total, the stage, and that the record may lag one exchange.
7. **Ending is an offer, never automatic.** `end_conversation` sets a wrap-up on the version
   for that reply. While it is still the last turn, the workspace shows "Your partner wrapped up
   the conversation" with **End session** and **Keep talking**, and hands-free listening is
   held until the learner picks. Saying anything else also clears the offer. Ending stays the
   learner's choice because it cannot be undone.
8. **The scene card** in the conversation column shows the shop, the menu with prices, the
   order and total as recorded, and the stage. It says which model keeps it, or that it is the
   test manager.

## Consequences

- Default local setup: `SCENE_MANAGER_MODEL=qwen2.5:7b-instruct`, the conversation model
  already loaded, so no extra memory. It is idle right after a reply. On the draft
  `backend/evals/scene_manager_cases.json` (15 exchanges, developer-written,
  `scripts/eval_scene_manager.py`), on 2026-12-07 it got 14 of 15 cases fully right, with all
  orders right. qwen3.5 9B with thinking off got 13 of 15. Both failed the injection case, where
  the learner tells the manager to end. That only opens the offer, which the learner dismisses.
- A request to the conversation model may queue briefly behind a manager request (~0.5 s) if
  the learner answers instantly and both run on the same Ollama model.
- Editing a transcript later does not change the scene: like the AI replies, the scene records
  the conversation as it happened.
- Not yet used by analysis or the summary, and only the restaurant has a setting. Travel and
  work scenes, scenario progress, hints and steering are possible later tools.
