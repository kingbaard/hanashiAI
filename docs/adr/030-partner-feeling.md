# ADR 030: The partner's feeling on the robot's face

**Status:** Accepted (requested 2026-12-11) · **Date:** 2026-12-11 · **Amends:** ADR 009 (the scene manager also judges a feeling); API spec (`SessionScene.feeling`)

## Context

The robot avatar showed only what the partner was doing (listening, thinking, speaking, laughing). The learner
wanted it to show how the partner feels.

## Decision

1. After each reply, the scene job asks the scene manager (`feeling-prompt-1`, temperature 0) for one word from a
   fixed list: neutral, happy, excited, surprised, sad, embarrassed, annoyed, worried. It is asked at the same
   time as the manager's usual request, so the scene is not later; the reply path never waits for it.
2. A word not on the list, or a failure, leaves the previous feeling. The feeling is stored in the scene state
   (`feeling`, with the reply it follows and the prompt version) and returned as `SessionScene.feeling`. No
   migration: the scene state is JSON.
3. The robot shows it with its brows, eyes and cheeks at all times, and with its mouth while idle or ready;
   speaking, listening and thinking keep their own mouths. Asleep or confused, no feeling is shown. The image's
   label says it ("AI partner: speaking, looks sad").
4. It is a guess from the partner's words for a friendlier picture, not a measurement and not shown as one. In
   group scenes it is the main partner's.

## Test

Gemma 4 12B through the live API: a lottery win → happy, losing the money → sad, jokes → happy, a hair in the
ramen (to the waiter) → worried, a table for one → neutral. All eight faces were checked in the browser.

## Consequences

- One more short request to the local model per reply, alongside the scene manager.
- The face changes a moment after the reply starts, when the scene job finishes.
