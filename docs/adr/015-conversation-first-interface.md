# ADR 015: Conversation-first interface

**Status:** Accepted (requested 2026-12-10) · **Date:** 2026-12-10 · **Amends:** PRD §3 and FR-018 (how the side-by-side workspace is reached); TDD §6.5 (layout)

## Context

`design.md` (project root) describes a new visual identity and asks for a screen where the
partner, taking turns and the microphone come first. The PRD asks for the transcript and the
analysis side by side with four tabs (FR-018, §3.3). The old screen met the PRD but gave the
analysis half of the window while the learner was talking, with every microphone setting always
visible.

## Decision

1. **Two situations, two layouts.** While talking: partner | transcript, with the microphone
   below. **Feedback** in the session bar, or the feedback line under any reply, opens the
   analysis beside the transcript. When a session has ended it opens as a review: transcript and
   analysis in equal halves, starting with Conversation Analysis. FR-018 and the four tabs are
   kept; only the starting state changes.
2. **Nothing behind the screen changed.** Same API, streaming, interruption, retries, revision
   checks and analysis. The frontend talks to the same endpoints.
3. **Colours only from tokens.** `frontend/src/styles/theme-colors.css` is a copy of the file in
   the project root. Light and dark follow the device unless chosen in Settings (kept in the
   browser; a script in `<head>` applies it before the first paint).
4. **Pages:** Home, Practice (setup), History, Dictionary, Settings, plus Sources. A session has
   no navigation rail, only a way back. There is no Vocabulary page, because saved words do not
   exist yet.
5. **The level can be changed in the setup.** It is the same saved setting as before; starting
   waits until it is stored, because the server reads it from there.
6. **Fonts and icons are served by the app** (`@fontsource-variable/inter`, `noto-sans-jp`,
   `lucide-react`); no request goes to a font service.

## Where this differs from design.md

- No hint or translation buttons: the features do not exist. An empty conversation shows one
  fixed example of a first line for the scenario and politeness level instead.
- The partner has no name on screen: the API does not expose the persona, and this change does
  not touch the API. A general role ("Restaurant staff") is shown.
- No "Everyday life" scenario: there is none.
- Looking up a word opens its entry under the sentence, as before, not in a drawer.
- Confirmations (end, delete) still use the browser's own dialog.

## Consequences

- Replaying a turn in the transcript is a single button without a seek bar; the Reply Analysis
  tab keeps the full player.
- Below 1200 px the analysis slides over the conversation; below 900 px the partner becomes a
  small header. Phones are usable for layout, but phone audio is still not a supported target.
