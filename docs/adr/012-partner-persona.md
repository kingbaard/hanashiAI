# ADR 012: The conversation partner is a person, with a persona per session

**Status:** Accepted · **Date:** 2026-12-07 · **Amends:** TDD §5.3 (persona in the conversation context); conversation prompt `conversation-6` → `conversation-7+personas-1`

## Context

The partner still felt like an assistant after the Gemma 4 switch (ADR 010):
- **It interviews.** It asked a question in nearly every reply: 90% of replies on the trap cases below ended in one.
- **It accommodates.** It reassured the learner, offered help, and suggested topics.
- **It has no life of its own.** It rarely gave an opinion or a detail about itself.

The prompt already said "not an assistant or a teacher". A rule alone does not override an instruction-tuned model's habits. Training a preference adapter (DPO on the 401 pairs in `evals/preference/`) is the stronger fix. It is also slower, tied to one model, and hard to judge without a measure. So the cheap steps were tried first, with a measure.

## Decision

1. **A persona per session.** `app/domain/personas.py` has a pool of four per scenario. Each persona has:
   - a name and who they are;
   - a personality;
   - interests and opinions;
   - today's mood;
   - their own aim in the scene, such as a waiter wanting you to try his favourite dish, or a 先輩 worried about Friday's deadline.

   **How it is picked and stored:**
   - **Picked per session:** seeded by the session ID, so it is stable for every reply and reproducible, and nothing is stored.
   - **Favourite dish:** in a restaurant, it is picked from the session's real menu.
   - **Versioning:** the pools are versioned with the prompt (`PROMPT_VERSION = "conversation-7+personas-1"`), which every AI turn stores.
2. **The prompt is rewritten around being a person.** The rules tell the partner to:
   - react as itself;
   - make most replies not end in a question;
   - avoid both interviewing and bare reactions;
   - never offer help, reassurance, praise or topic suggestions beyond what the role needs;
   - react to rudeness as a person would;
   - after "I don't understand", say it again more simply without remarking on difficulty;
   - bring in one persona detail only when it connects, and never recite the profile.
3. **Fixed rules first.** The rules are identical for every session and come first. The session's part follows: role, persona, register, level, scene facts and examples. A model server that caches prompt prefixes (Ollama, vLLM) can then reuse the rules.
4. **Example replies** for standard Japanese only. There are two or three per scenario and register, and they are about other situations than the eval's trap cases. Dialect styles get none, because standard-Japanese examples would pull them back toward 標準語.
5. **A measure:** `scripts/eval_partner.py` has 16 held-out "assistant-trap" turns:
   - no hobbies;
   - one-word answers;
   - "what should I talk about?";
   - "this is boring";
   - "I don't understand";
   - a rude customer;
   - thanks after directions;
   - a reluctant colleague;
   - and others.

   It compares v6 (frozen in the script), v7 without examples, and v7, scoring each reply three ways:
   - **Heuristics:** whether the reply ends in a question, and a list of helper phrases.
   - **A blind judge:** the same model, with a rubric, seeing one reply at a time and not the variant.
   - **A blind A/B sheet for a human:** `blind.md`, with the key kept apart, scored by `--score-blind`.

The persona is not shown to the learner, and the analyzer and scene manager are not told it.

## Measurements (2026-12-07, Gemma 4 12B, thinking off, draft cases, one machine)

**Partner eval:** 16 cases × 5 runs, temperature 0.7, report `.data/evals/partner-20261207-191021`.

| | v6 | v7 without examples | v7 |
| --- | --- | --- | --- |
| Ends with a question | 90% | 25% | 24% |
| Judge: says something of its own | 25% | 69% | 71% |
| Judge: question only | 9% | 0% | 0% |
| Judge: sounds like a person, mean 1–5 | 4.58 | 4.78 | 4.89 |
| Helper-phrase list | 8% | 5% | 0% |
| Judge: "helper" | 34% | 39% | 38% |
| Mean characters | 31 | 38 | 38 |

**Reading the replies:**
- **v6:** answers "特にないよ" (no hobbies) with 「休みの日はいつも何をしてるの？」 every time, and "この話、つまらない" with 「何の話がしたい？」.
- **v7:** answers 「え、そんなこと言う？まあ、カレーの話はちょっと普通すぎたかな。」, disagrees, and as a colleague replies 「金曜日の締め切りは動かせない」.

**Caveats:**
- **The judge's "helper" flag is noise.** It flags things that are right for the role: 「お気をつけて」, a waiter recommending a dish, a hotel clerk's 「他にお手伝いできることは」. It did not separate the variants.
- **The examples add little measurable.** v7 and v7 without examples differ within run-to-run variation. They were kept: they cost about 100 tokens, and the helper-phrase count was lower with them.
- **The judge is the model under test.** Its numbers are a development signal. The human rating below is the measure that counts.

**Human blind rating (2026-12-07).** The project owner rated all 80 v6/v7 pairs of this run, shown as A and B in random order (`blind.md`, `answers.json`).

| v7 preferred | v6 preferred | No preference |
| --- | --- | --- |
| **42** | 11 | 27 |

- **Significance:** two-sided sign test on the 53 decided pairs, p ≈ 2×10⁻⁵.
- **Where v7 won most:** restaurant-tasty 5–0, the open-ended free-conversation cases (ask-partner, boring, opinion, no-hobby) and work-reluctant.
- **Even:** free-tired was rated a tie 5 times; work-done and travel-thanks were even.
- **Travel-first-time:** v6 won 2–1.
- **Where v6 won, the v7 reply had:**
  - its mood or worry dumped on the learner (work-done: 「正直、スケジュールが少し遅れている気がして…」);
  - an unrelated aside (to a rude customer: 「このあたりは最近、急に寒くなってきましたね」);
  - a helper line (「何か他に手伝えることはありますか？」);
  - a closing remark where v6 kept the scene going (「ゆっくり休めるね」 against 「これから何をするの？」).

**Prompt iterations:**
- **First v7:** persona first. The partner dumped its profile (a non sequitur about bread in a ramen chat) and repeated its mood.
- **Second:** the instruction "bring in one detail only when it connects" fixed most of the dumping.
- **Third:** the rule about saying it again more simply stopped 「難しい言葉を使ってしまいましたね」.
- **Fourth:** with personas, 12% of replies on the regression eval ran over three sentences, as the partner pushed its aim all at once. "Work toward it over several turns" and a tighter length rule brought this to 0%.

**Regression eval** (`scripts/eval_conversation_models.py`, 10 cases × 5 runs; cases now get a persona as in production):

| | conversation-6 | conversation-7 |
| --- | --- | --- |
| Clean replies | 100% | 98% |
| First sentence ms, p50 / p90 | 212 / 275 | 338 / 411 |
| Asks a question | 60% | 12% |
| Mean characters | 28 | 36 |

- **The dirty reply:** 「thesisのせいで…」. The persona text is English, and its word leaked once in 50 replies.
- **Latency:** the prompt grew from about 400–600 to 860–1000 tokens. On these cases, back to back with different prompts, the first sentence is about 125 ms later. In a live session, consecutive turns share the prefix. The analysis and scene-manager jobs on the same model may evict it, which has not been measured.

## Consequences

**Benefits:**
- The partner reacts, gives opinions and has a life. It asks questions about a quarter of the time instead of almost always.

**Costs:**
- About 125 ms more before the first sentence in the eval.
- Replies are about 7 characters longer.
- A rare English word from the persona text can leak, as in 「thesis」. Keeping the persona text in English keeps the prompt readable; the stay-in-Japanese rule catches most cases.

**Still wrong, and left for training:**
- A bare reaction to "no hobbies" in some runs.
- 「ゆっくり休んでね」 to a tired one-word answer.
- 「何でもいいですよ。最近、何か楽しいことありましたか？」 to "what should I talk about?".
- A persona opinion that does not connect (bread vs ramen).

**Training:** if DPO is trained (the base-persona adapter discussed alongside ADR 007), `evals/build_preference_pairs.py` must be rebuilt with this prompt and personas. Its candidate prompt differs. `scripts/eval_partner.py` is the before-and-after measure.

**Learner experience:**
- **What the learner sees** *(changed 2026-12-10, see the amendment)*: the name, and one line about them.
- **Pools change sessions.** Changing a pool changes the persona of existing sessions, even mid-session. This is why the pools carry a version.

## Amendment: the learner knows their partner (2026-12-10)

The learner now sees the partner's name (with reading) and a short line such as "Office worker in
Yokohama". `GET /sessions/{id}/scene` has `partner`.

| Partner | Relationship | Name shown |
| --- | --- | --- |
| Free conversation, casual | friend | from the start |
| Work / school | colleague | from the start |
| Free conversation, polite | stranger (just met) | once they say it |
| Restaurant, travel | stranger | once they say it |

- **"Says it"** is a text check on the replies as heard (`says_own_name`), not a model's judgement.
  Two-character names count anywhere except when addressing someone (田中さん). 森, which is also
  "forest", and names in kana count only where a name is introduced (森です, もりと申します).
- **Nothing is stored.** If the learner interrupts before the name, or replaces the reply that
  contained it (ADR 016), the name is unknown again.
- **The partner is told** how well they know each other (`conversation-9`): friends and colleagues
  do not introduce themselves; strangers give their name when asked, in return for the learner's, or when their role would.
- Personality, mood and aims stay hidden. The learner finds those out by talking.
