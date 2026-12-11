# ADR 019: A voice that fits the partner, chosen before the conversation

**Status:** Accepted (requested 2026-12-10) · **Date:** 2026-12-10 · **Amends:** ADR 004 (one configured voice for everyone), ADR 018 (the opening line waits for the voice); API spec (`/sessions/{id}/voices`, `/sessions/{id}/voice`, `/voices/{id}/sample`, `Session.choosing_voice`)

## Context

Every partner spoke with the same female voice, including 健太 and a described grandfather.

## Decision

1. **A step between setup and conversation.** The app proposes a voice; the learner can hear it, pick
   another and begin. It is a state of the session page (`choosing_voice`), so leaving and returning
   does not skip it. Sessions from before have no proposal and keep the configured voice.
2. **Thirteen VOICEVOX voices**, listed in the adapter: 6 female, 7 male. Chosen for natural speech and
   for terms that need only the credit (`/speaker_info`, read 2026-12-10). 青山龍星 is left out because
   companies must ask first. Descriptions follow voicevox.hiroshiba.jp; the age groups are ours.
3. **A rule matches the app's own partners**, whose gender and age are known: gender first, then age,
   and the session ID decides between equals. No model, no waiting.
4. **The scene-manager model matches a described or named partner**, limited by schema to the offered
   voices. The app does not guess gender from words itself. If it fails, the configured voice is
   proposed. The proposal is stored with its source.
5. **The learner decides.** The voice is fixed at that point and used for every reply. If the partner
   speaks first, their line is written while the learner chooses and spoken afterwards.
6. A voice no longer offered (another TTS provider) falls back to the configured one. With fewer than
   two voices the step is skipped.

## Consequences

- There is no elderly female voice in the set; a grandmother gets an adult one.
- `TTS_VOICE` is now the fallback, not the voice of every session.
- An API client that lets the partner speak first must also confirm a voice, or the line stays silent.
- Dialect partners use the same voices, with standard intonation (as before).
