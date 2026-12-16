# ADR 048: Two partners at once

**Status:** Accepted (requested 2026-12-15) · **Date:** 2026-12-15 · **Amends:** ADR 017, 019, 024, 027, 037.
**Migration:** 0028 (`sessions.friend_voice`). **API:** `SessionSetup.friend`, `friend_name`;
`SessionScene.companion`; `/scene/poke?who=`; `SessionVoices.friend`; `VoiceChoice.friend_voice`.

## Context

Group scenes (ADR 027) added a second person, but as a lesser one: picked at random from the pool,
absent from the sidebar, never acting, never poked, and with a voice the learner could not choose.
The learner asked for two full partners.

## Decision

1. **Described like the partner.** "Add a second partner" (the old "Bring a friend") takes an
   optional description (up to 1,000 characters) and name. Either alone turns the group scene on
   (`SessionSetup.with_friend`). Without them the pool friend is used as before. A described second
   partner without a name gets a surname from the same list as a described partner, never the
   partner's. How they know the others is as described; if it does not say, as in ADR 027.
2. **Both in the sidebar.** `SessionScene.companion` (null with one partner) names them from the
   start, since the learner brought them. The sidebar shows one partner at a time. A two-button
   switch above the name picks whose name and description are shown. The second partner's robot
   is recoloured and shows the live mood but not the feeling.
3. **Either acts.** The scene manager is told about both (`second_character`). In a group scene
   `act` must say `who` acts (`partner` or `second`); the server writes the line with that
   person's name. This applies after replies (ADR 024), on /poke (ADR 037) and in response to a /do
   (ADR 039).
4. **/poke names who.** `/poke 美咲` (honorifics ignored) sends `who`. The server makes that one act
   whatever the model answered. `second` with one partner is 409 `cannot_direct`; an unknown name
   is refused in the panel.
5. **Their voice is chosen too.** The voice page offers a second choice, matched to them among the
   voices other than the partner's. The learner may pick any voice, even the partner's. Stored in
   `sessions.friend_voice`; a voice no longer offered falls back to the match.
6. Age rules count the second partner's description as they do the partner's (ADR 021, 047).

## Test

Gemma 4 12B, live, one session (a coworker and his teasing childhood friend at an izakaya), 3
replies and 3 pokes:
- Both kept their own character and answered whoever was addressed.
- `/poke` with the friend made the friend act; with the partner, the partner; after a reply the
  scene manager chose the friend by itself.

Automated tests: `tests/test_second_partner.py`, `tests/test_group_scene.py`, and the frontend tests
for setup, the sidebar, `/poke` names and the voice page. The voices were not listened to.

## Known limits

- The feeling (ADR 030) is still the first partner's alone; the sidebar does not switch by itself
  to whoever is speaking.
- ~~The partner's reaction after a /poke of the second partner is written by the same model in
  group format, so either may speak.~~ Since ADR 049 the one who acted speaks.
- Feedback and titles read replies with names, as in ADR 027.
