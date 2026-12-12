# ADR 029: Slash commands in the typed box

**Status:** Accepted (requested 2026-12-11) · **Date:** 2026-12-11 · **Amends:** ADR 014 (a learner's direction may follow a reply that already has a line); API spec (`POST /sessions/{id}/scene/direct`, `POST /sessions/{id}/suggestions`, `NarrationOut.kind` `direction`)

## Context

The learner wanted to steer the scene and to get help mid-conversation without leaving it, typed like the slash
commands of a chat tool.

## Decision

1. **Commands are typed in the reply box** and run on Enter; typing `/` lists them and Tab completes a name. They
   are never sent to the partner, stored as turns or analysed. The same commands are in an **Actions** menu
   beside Options under the conversation, for learners who would rather click (also when speaking, not typing);
   `/say` and `/scene` ask for their text there.
2. **`/scene <wish>`** asks the scene manager (`direction-prompt-3`, separate request, called by the API, not a
   job) to make it happen after the latest finished reply: a line (`kind: direction`, with English), and a move
   if it takes them somewhere, in which case 「…に移動しました。」 is added if the model wrote no line. The usual
   checks apply (never the learner, no dialogue). A wish that cannot happen, or produces nothing allowed, returns
   409 `cannot_direct` with the manager's reason; before any reply, 409 `nothing_to_direct`. The scene manager's
   own lines stay one per reply; a direction may come in addition. The partner is told with the next reply, as
   for narration. The wish is data: it cannot change the partner's or the manager's rules.
3. **`/suggest`** and **`/say <English>`** ask the analysis model (`suggestions-prompt-1`) for three short lines the
   learner could say now, in the session's register and level, with English and furigana. "Use" puts one in the
   box; the learner still sends it themselves. Nothing is stored. The request has its own temperature
   (0.7; the analysis model's is 0), so asking again gives other lines; 0.9 varied more but once gave
   ungrammatical Japanese. The partner's name is given (`suggestions-prompt-2`), so no 〇〇 placeholder.
4. **`/english`** translates the latest reply (ADR 028); **`/replay`** plays it again; **`/end`** ends the session
   (with the usual confirmation); **`/help`** lists the commands.

## Test

Gemma 4 12B through the live API: snow, a dragon, a phone call and a crowded restaurant became lines in 0.4 to
0.7 s, with the partner reacting in the next reply; "speak English" was refused with a reason; going to karaoke
or a window table moved the setting (after a prompt change; the first wording only narrated). `/suggest` and
`/say` gave fitting options in 1 to 2 s. Browser: `/scene` and `/suggest` shown with no console errors.

## Consequences

- Each command is one more request to the local model, made only when asked.
- A move's English uses the place's English name as written by the model ("You went to Karaoke bar.").
- Suggestions are not checked by the analyzer; they can be slightly off the conversation.
