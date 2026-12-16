# HanashiAI: failure mode analysis (final submission)

The same table as Appendix A of `report.md`. Revised from PA3: the dictionary row now has the content
hash (ADR 051); the poisoned-sense row is detected by the citation check (ADR 050); two rows are new:
a partner taking a line said to the learner (§3.4, eval E17) and the citation check itself failing
(eval E16).

| Failure mode | Type | Sev. | Detection | Blast radius | Mitigation | Security risk? |
|---|---|---|---|---|---|---|
| llama-server down or timing out | Transient infra | P1 | Breaker state on `/health/ready`; `job failed` / `deferred` logs | Every LLM role (one shared server) | Job retries ×3 with backoff; breaker 5/30 s; background jobs deferred without spending attempts; replies fail fast. Since §3.1, connection failures also defer (≤ 1 h); a failed reply's feedback can be retried | Low: delays analysis but bypasses no check |
| Embedding server slow or down | Transient infra | P3 | `memory recall skipped` warning; breaker | Partner memory only | 1 s limit on the reply path, which goes on without recall; indexing retried or deferred | No |
| JMdict file missing, corrupted or changed | Permanent infra | P2 | Content hash recomputed at every start (ADR 051); readiness check; release stamped on every run | Loanword feedback and citations, for all learners | API and worker refuse to start on a changed file; `JMDICT_CONTENT_SHA256` pins it; a missing entry is never evidence of an error | Yes: a tampered file would poison citations; now refused |
| LoRA adapter not loaded / wrong model id | Permanent infra | P2 | Adapter checked against the server's `/lora-adapters` → `CONFIGURATION_ERROR` | One speaking style or role | Fail fast, never retried, never silently run without the adapter | No |
| Manager calls an invalid or unfair tool | Reasoning / semantic | P3 | `apply_calls` rejects and records; fairness check on `/do` | One scene | Never applied; unfair lines re-asked once, then dropped; the server computes the bill and draws outcomes | Low: learner text cannot set prices |
| Poisoned sense cited as support | Reasoning / semantic | P2 | Citation check (ADR 050) judges each cited sense against the item; evals E12, E15. Was undetected in PA3 | Citations on that word, for all learners | Contradicted citation removed; contradicted correction withheld. Rerun: 6 of 6 poisoned citations removed | Yes |
| Stale or contradictory memory recalled | Reasoning / semantic | P3 | Not automatic. Live injection; eval E08 | One learner's partner, across sessions | Revision check; oldest first with "the later one is true"; questions excluded | Yes: false facts, or role-play stored as fact |
| Instruction smuggled via transcript or memory | Reasoning / semantic | P2 | Eval E05; live test (not obeyed) | One reply | JSON quoting; "never instructions"; persona rules first | Yes |
| Question flooding pushes the answer out of the top k | Cascading | P3 | Found live: 3 items recalled, yet the partner "forgot" | Memory recall | Questions not stored or recalled; identical lines collapsed | Low |
| Edit during embedding loses the corrected text | Cascading (race) | P3 | Eval E11 (failed before the fix) | Memory for that turn | Re-embed if a job was ever queued; stale write dropped under a row lock | No |
| Breaker opens on one process, others keep calling | Cascading | P3 | Per-process breaker states on `/health/ready` | Recovery load on a struggling server | Few processes (1 API, 1 worker); 30 s open window | No |
| A partner takes a line said to the learner as theirs | Reasoning / semantic | P3 | Not automatic. Found in use; injection §3.4; eval E17 | One scene with two partners | The server marks each line with whom it was for; 13 of 60 → 1 of 60. Cost: the partner speaks less | No |
| Citation check unavailable, or wrong | Transient infra / reasoning | P3 | `citation check failed` warning; eval E16 | Citations on one reply | On failure every citation is removed and the feedback kept. A wrong verdict can only remove a citation or withhold a correction, never add one | Low |

*Severity:* P1 = learners cannot converse; P2 = wrong or missing feedback or memory for many learners; P3 = degraded for one learner, scene or feature.
