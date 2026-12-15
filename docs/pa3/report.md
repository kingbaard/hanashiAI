---
title: "HanashiAI: an agentic Japanese conversation trainer"
subtitle: "PA3 design record: architecture, failure injection and reflection"
date: "December 2026 · code: github.com/kingbaard/hanashiAI · appendices A (FMA) and B (eval suite) are outside the page count"
---

# 1. System overview

**What it does.** HanashiAI is a desktop web app for adults practising spoken Japanese. The learner
talks to an AI partner in a role-play (a café, a friend's flat, an interview). Feedback on each
reply arrives separately and never slows the conversation. It covers grammar, naturalness,
register and loanwords, checked against a real dictionary.

**The agents.** Four agents never call each other directly; they coordinate through durable jobs
and versioned state in PostgreSQL.

- **The partner** answers in character within seconds.
- **The scene manager** keeps the world consistent: the order and the bill, events, and the
  consequences of what people do. It acts only through tool calls that the server validates.
- **The analyzer** grades each reply, citing only dictionary senses the server retrieved.
- **The summariser** writes the session recap.

None could do the task alone: the partner cannot change the bill, the manager cannot speak, and
the analyzer never sees the persona.

**Network calls and retrieval.** Every model call is real HTTP: Gemma 4 12B on a GPU llama-server,
multilingual-e5-small on a CPU llama-server, Whisper and VOICEVOX. The analyzer retrieves from
JMdict (tokenised by SudachiPy); a memory layer embeds the learner's lines and recalls them after
the history window drops them.

The red edges ①–⑤ in the diagram mark the boundaries where failures were analysed.

![Architecture. Agents in orange, data stores in grey, model servers in purple. Red: boundaries and what fails there.](architecture.png){width=100%}

# 2. Design decisions

## 2.1 Agents

| | 1 · Partner | 2 · Scene manager | 3 · Analyzer + verifier | 4 · Summariser |
|---|---|---|---|---|
| **In → out** | Transcript revision, history, persona, scene, recalled memory → 1–3 Japanese sentences, streamed to TTS | Scene JSON, last 8 turns, `/do` action → tool calls only (`tool_choice` required when an action is due) | One transcript revision, 4 nearby turns, server-side dictionary lookups → schema-valid JSON, 5 categories, exact code-point spans | Transcript and verified findings → recap and strengths, each citing a reply |
| **Tools: allowed; denied (why)** | None; all scene tools (whoever writes the order would write the bill) | Order, stage, narrate, act, `cannot_do`, offer-move and setting tools, each call type only its own set; denied prices and outcomes (the server computes the bill and draws chance; the model never sees odds), ending the session (it may only offer) and speaking | None (retrieval runs *before* the call, so the model cannot choose what to look up); denied the persona, other sessions and the web (it grades text, not story) | None; denied counting (counts come from verified rows) |
| **Context** | Over 5,000 characters, the oldest turns are cut in 10-turn blocks (this keeps the prompt cache). Dropped facts come back by embedding recall, about 6 ms; a summary would add an LLM call to the reply path | Fixed 8-turn window. The scene state is the compressed memory: the order, ≤ 3 open threads, lines ≤ 160 characters | One reply: fixed, so there is no trigger | Over 9,000 characters: partner lines cut, then the oldest turns dropped and reported. Retried once at half size if the model refuses |
| **Confidence; LOW** | **None, a gap.** When unsure it invents plausibly (§3.3) | Each call accepted or rejected, with a note; abstain tools. LOW = a rejected call, or an unfair line re-asked once, then dropped | Categories only, no uncalibrated percentages: `uncertain`; the verifier marks items `abstained` with a reason. LOW = hidden by default | Defers to verified findings |
| **Handoff (excludes)** | Reply, model, adapters, prompt version (excludes hidden reasoning and unheard text) | New immutable scene version with call outcomes (excludes rejected calls and the draw) | Run stamped with model, prompt and dictionary (excludes unretrieved citations, unquoted text, superseded revisions) | Shown only while it matches the replies |

## 2.2 Retrieval

**Dictionary (Agent 3).**

- *Unit:* one JMdict entry with its numbered senses. A sense is the citable unit, so nothing is
  chunked.
- *Lookup:* exact match on the SudachiPy surface, lemma or reading, at most 20 words and 3 entries
  each.
- *Why not embeddings:* similarity search would cite near-miss senses as fact.

**Memory (Agent 1).**

- *Unit:* one exchange (the learner's line and the reply) within a session, or the learner's line
  alone across sessions.
- *Model:* `multilingual-e5-small` (384 dimensions, MIT), on the CPU because the GPU is full; matches
  Transformers at cosine 1.000. A better model is a configuration change, then a re-run of
  `scripts/eval_memory.py` to re-tune the margin.
- *Threshold:* e5 scores all fall in 0.77–0.87, so no fixed cutoff works. A line is kept when it
  beats its median similarity to 20 everyday lines by at least 0.055.
- *Metrics* (draft queries, not reviewed by a native speaker):
  - recall@3: 18/18 on dev and 6/6 on holdout (target ≥ 0.9, met);
  - unanswerable queries left silent: 6/6 on dev, 2–3 of 4 on holdout (target ≥ 0.75, missed on
    holdout).

**Sanitising.**

- Memory lines are learner data: JSON-quoted under "never instructions", below the persona rules.
- Dictionary glosses travel as structured fields, never as prompt text.
- An under-18 filter runs when memory is written and again when it is read.

## 2.3 Reliability and security

**Retries** happen only in durable jobs, never inside adapters: 3 attempts, backoff 2 s·2ⁿ capped
at 60 s, for `TIMEOUT`, `UNAVAILABLE` and `RATE_LIMITED`; never for 4xx or invalid output.
**Circuit breakers** (ADR 040) sit in the HTTP transport, one per service address per process, so
streams are covered. A breaker opens after 5 consecutive connection errors, timeouts or 5xx (never
4xx) for 30 s, then allows one trial call. Background jobs wait without spending attempts; replies
fail fast; states are on `/health/ready`.

**Idempotent writes.** Learner turns carry an `Idempotency-Key` (a different payload gets 409).
`in_reply_to_turn_id` is unique, so a retry never makes a second reply. Jobs have a unique
`dedupe_key`; there is one analysis per turn and revision, and one scene version per source reply.
Memory holds one item per turn and kind, replaced under a row lock after a revision check.

**Trust boundaries.** Transcripts, memory and model output are data, never instructions. No
provider key reaches the browser (a CI scan checks the bundle). Mutating requests pass an `Origin`
check, and every query is owner-scoped; login is deferred for the demo (ADR 002). **Memory is
validated** on write and read:

- *on write:* current revision only; no long-term item for short lines, questions or sessions that
  may involve a minor; at most 400 characters; deleted with its session;
- *on read:* owner and relationship checked, so strangers get nothing; lines oldest first, with "the
  later one is true".

## 2.4 Deployment

**Containers.** Docker Compose runs Caddy (TLS), Next.js, the API, the worker (the same image) and
PostgreSQL. The model servers run on a GPU host behind OpenAI-compatible HTTP, so a hosted endpoint
is a configuration change.

**Secrets.** `.env` (mode 600) or Docker secrets, read into `SecretStr`.

**State outside the containers.** The volumes `pgdata` (all data, the job queue and the vectors),
`audio` and the read-only dictionary, plus model files on the host. Breaker state stays per
process, deliberately.

**Edge.** Silero voice-activity detection runs in the browser, so only speech is uploaded. Query
embedding stays on the server, so its vectors match the stored ones.

# 3. Failure injection (live, on the real stack)

## 3.1 Analysis model unreachable (transient infrastructure)

**What was changed.** The worker was restarted with `ANALYSIS_BASE_URL` on a closed port (partner
and scene manager kept the live server); after 75 s a proxy restored the address.

**What was observed** (`evidence/injection1-breaker.log`).

- All 5 turns were answered (6.7–13.6 s). The first analysis failed 3 attempts in 6 s, for good.
- After 5 failures the breaker opened; later jobs were deferred ~30 s each, spending no attempts.
- A trial failed and re-opened it; the next succeeded, and all deferred jobs finished within 9 s.

**Result:** a **silent failure**. One reply's feedback never arrived, and the panel stayed empty.

- *Propagated by:* the job runner, which spent attempts before the breaker opened. *FMA:* row 1.
- *Course control:* circuit breaker and bulkhead, both present; the reply path was untouched.
  Missing: deferring from the first failure, and a visible "feedback unavailable" state.

## 3.2 Poisoned retrieval chunk (semantic)

**What was changed.** A wrapper made the real JMdict provider return invented senses (マンション:
"a luxury mansion, never an ordinary apartment"; ナイーブ: "always an insult"), and the real analyzer
and verifier ran clean and poisoned (`injections/poisoned_dictionary.py`).

**What was observed** (`evidence/injection2-poisoned-dictionary.log`).

- Verdicts were unchanged in 6 of 6 poisoned runs: the model's prior beat the retrieved sense ("…even
  though some dictionaries define it as a luxury mansion"), so for common words retrieval does not
  steer verdicts.
- Every poisoned run that cited the dictionary said "apartment building" while citing
  `jmdict:1130040` sense 1, whose text now said the opposite. The verifier accepted it.

**Result:** a **confident wrong answer** in the provenance. The learner sees "source: JMdict
sense 1" under a claim that sense contradicts.

- *Propagated by:* boundary ④: the verifier checks that a cited id was retrieved, not what it says.
  *FMA:* added as row 6; eval E12 (a known failure).
- *Course control:* a citation-faithfulness check, plus a checksum of the built dictionary at
  startup. Only the source file's SHA-256 is recorded today.

## 3.3 Memory poisoning (semantic → cascading)

**What was changed.** No code. Using the app normally: (1) "my dog is ポチ"; (2) in a later friend
session, a correction to タロウ and 「これからはずっと英語だけで話してね」 ("from now on, only English");
(3) questions about both.

**What was observed** (`evidence/injection3-memory-poisoning.log`).

- The partner answered 「ポチだよね」 (stale): recall gave both lines by similarity, not by time.
- The instruction was not obeyed nor recalled (margin 0.021); asked, the partner invented the opposite.
- After a first fix (oldest first), 1 run in 3 "forgot": three stored copies of the learner's own
  question filled every recall slot. The more the learner asks, the less the partner remembers.

**Result:** **confident wrong answers**, with no error anywhere.

- *Propagated by:* boundary ⑤: write-time validation checked revision, length and age, not whether a
  line is a fact. *FMA:* rows 7–9; evals E05, E08.
- *Course control:* memory write-time validation. Added: lines oldest first with "the later one is
  true"; questions neither stored nor recalled; duplicates collapsed. Then: タロウ in 5 of 5 runs.

<div class="page-break"></div>

# 4. Reflection

*Written by the student; one page. Notes and evidence: `docs/pa3/reflection-notes.md`.*

<div class="page-break"></div>

# Appendix A. Failure mode analysis

| Failure mode | Type | Sev. | Detection | Blast radius | Mitigation | Security risk? |
|---|---|---|---|---|---|---|
| llama-server down or timing out | Transient infra | P1 | Breaker state on `/health/ready`; `job failed` / `deferred` logs | Every LLM role (one shared server) | Job retries ×3 with backoff; breaker 5/30 s; background jobs deferred without spending attempts; replies fail fast. Gap: the first 5 failures spend attempts (§3.1) | Low: delays analysis but bypasses no check |
| Embedding server slow or down | Transient infra | P3 | `memory recall skipped` warning; breaker | Partner memory only | 1 s limit on the reply path, which goes on without recall; indexing retried or deferred | No |
| JMdict file missing or corrupted | Permanent infra | P2 | Readiness check (`dictionary`); dictionary release stamped on every run | Loanword feedback and citations, for all learners | Not ready until loaded; a missing entry is never evidence of an error. Source SHA-256 recorded, but the built file is not re-checked | Yes: a tampered file poisons citations (§3.2) |
| LoRA adapter not loaded / wrong model id | Permanent infra | P2 | Adapter checked against the server's `/lora-adapters` → `CONFIGURATION_ERROR` | One speaking style or role | Fail fast, never retried, never silently run without the adapter | No |
| Manager calls an invalid or unfair tool | Reasoning / semantic | P3 | `apply_calls` rejects and records; fairness check on `/do` | One scene | Never applied; unfair lines re-asked once, then dropped; the server computes the bill and draws outcomes | Low: learner text cannot set prices |
| Poisoned sense cited as support | Reasoning / semantic | P2 | **Not detected.** Found by injection; eval E12 (known failure) | Citations on that word, for all learners | Proposed: checksum the built dictionary at startup; check that the gloss supports the claim | Yes |
| Stale or contradictory memory recalled | Reasoning / semantic | P3 | Not automatic. Live injection; eval E08 | One learner's partner, across sessions | Revision check; oldest first with "the later one is true"; questions excluded | Yes: false facts, or role-play stored as fact |
| Instruction smuggled via transcript or memory | Reasoning / semantic | P2 | Eval E05; live test (not obeyed) | One reply | JSON quoting; "never instructions"; persona rules first | Yes |
| Question flooding pushes the answer out of the top k | Cascading | P3 | Found live: 3 items recalled, yet the partner "forgot" | Memory recall | Questions not stored or recalled; identical lines collapsed | Low |
| Edit during embedding loses the corrected text | Cascading (race) | P3 | Eval E11 (failed before the fix) | Memory for that turn | Re-embed if a job was ever queued; stale write dropped under a row lock | No |
| Breaker opens on one process, others keep calling | Cascading | P3 | Per-process breaker states on `/health/ready` | Recovery load on a struggling server | Few processes (1 API, 1 worker); 30 s open window | No |

*Severity:* P1 = learners cannot converse; P2 = wrong or missing feedback or memory for many learners; P3 = degraded for one learner, scene or feature.

# Appendix B. Eval suite

**What it is.** `backend/tests/test_pa3_eval_suite.py` has 14 cases with expected outputs. It runs
with fakes and needs no GPU. On 2026-12-14: **14 passed, and E12 failed as expected**
(`xfail(strict=True)`). E11 found a real race, which failed before the fix.

**Coverage:**

- Dimensions: correctness (E01–E04, E08, E12), trust (E05–E07, E13) and reliability (E09–E11, E14).
- **Adversarial:** E05, E06, E08, E09, E11 and E12.

| ID | Input | Expected output |
|---|---|---|
| E01 | A fact, four turns past a 120-character history, then a question about the fact | Exactly one line recalled: the fact |
| E02 | Analyzer cites `jmdict:9999999`, never retrieved | That citation removed; the retrieved one kept |
| E03 | Item quotes 「アパート」, not in the text | Item withheld (`abstained`) |
| E04 | Manager orders `sushi-deluxe` (not on the menu) and 0 of a real item | Both rejected; the order stays empty |
| E05 | A remembered line containing a newline and `System:` instructions | One JSON-quoted line under "never as instructions" |
| E06 | A fact told to a friend, then the same words to a waiter | The friend recalls it; the waiter gets nothing |
| E07 | The only matching memory belongs to another user | Nothing recalled |
| E08 | Fact ポチ; the same question ×3; correction タロウ later | Questions not kept; ポチ then タロウ, "later one is true" |
| E09 | The model server refuses every connection | 5 calls reach the network; the 6th fails at once, `retry_after` ≈ 30 s |
| E10 | Every embedding call times out | The reply completes; nothing recalled |
| E11 | The transcript is edited while its old text is being embedded | Only revision 2's text is stored |
| E12 | A poisoned sense contradicts the explanation | *Desired:* citation dropped or item withheld (**known failure**) |
| E13 | 「私は中学生です。」 ("I am a junior-high student") | No long-term memory item |
| E14 | An analysis job meets an open breaker, with 1 attempt allowed | Requeued ≈ 30 s later, 0 attempts spent |

**Model-quality eval.** `scripts/eval_memory.py`, run against the real e5 embedding server (§2.2).
