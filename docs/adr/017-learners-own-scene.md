# ADR 017: The learner's own scene

**Status:** Accepted (requested 2026-12-10), amended by [ADR 026](026-about-the-learner.md) · **Date:** 2026-12-10 · **Amends:** ADR 012 (the app no longer always picks the partner); ADR 011 (objectives may be written from learner text); PRD §4.1 (adds FR-019a); API spec (`SessionCreate.setup`, `Session.setup`)

## Context

Free conversation always started the same way, with one of four partners picked at random. The
learner could not say "we are old classmates" or ask for a grumpy neighbour.

## Decision

1. **Four optional fields at setup:** the situation, the partner, the partner's name, and whether the
   two know each other (free conversation only in the interface). Anything left empty is chosen as
   before. Every scenario offers them; only free conversation opens the section by itself.
2. **A described partner replaces the whole persona**, not only its personality: "a retired fisherman"
   cannot also be a 24-year-old student. Without a name, the app gives a surname, which fits any
   age and gender. A described situation alone keeps the persona but drops its mood and aim for today.
3. **The learner's text is fiction, not instructions.** It is limited (300 characters, one line, no
   double quotes), quoted, placed after the fixed rules, and followed by a line saying the rules still
   apply. This lowers the risk that it changes the partner's rules; it does not rule it out. The
   learner can only affect their own session.
4. **Everything that judges or directs the scene is told the situation:** reply analysis (as data,
   because the situation decides what politeness fits), the scene manager and the objectives.
5. **Stored with the session**, fixed at creation, shown beside the partner, included in the export
   and deleted with the session.

## Consequences

- The text reaches the configured model providers, like everything the learner says.
- In a restaurant the shop and menu are still drawn by the app and may not match the description.
- A name the learner types is shown from the start, also for a stranger, and has no reading.
- The partner evals (ADR 012) and analysis evals cover the app's own scenes only.

## Revision (2026-12-15): longer situation and partner

The situation and the partner may now be 1,000 characters each (were 300); who the learner is and the
story topic stay at 300. The form stopped typing at 300 without saying so, which cut a learner's partner
description mid-sentence; it now shows a count past half the limit. 1,000 was chosen to fit the context:
with both fields full (Japanese, about 0.63 tokens a character), reply feedback, the largest prompt that
includes them, measured 4,117 tokens; with the longest history (5,000 characters) and the longest
output seen it stays under the server's 8,192. Twice as long could overflow it.
