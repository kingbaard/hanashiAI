# ADR 040: Circuit breakers for model and speech services

**Status:** Accepted · **Date:** 2026-12-15 · **Amends:** TDD §5.2 (retries). No migration. API:
`ReadyResponse.breakers` (reported only).

## Context

Retries are owned by durable jobs: up to `JOB_MAX_ATTEMPTS` (3) attempts with exponential backoff
(2 s base, 60 s cap). When a model server is down, every job still calls it, waits for its own
timeout (up to 90 s), and spends an attempt, and analysis that was queued while the server was down
is lost for good after three attempts. Nothing stops the calls.

## Decision

- **One breaker per service address** (scheme, host and port), in each process. Every role on the
  same server shares it: here the conversation model, scene manager and analysis model share one
  llama-server, and VOICEVOX, Style-Bert-VITS2 and Whisper each have their own. A breaker in the
  API and one in the worker trip separately; nothing is stored.
- **In the HTTP transport**, below every adapter (`app/providers/breaker.py`, wired through
  `make_client`), so streamed replies are counted as well.
- **Counts only the service's own failures:** no connection, a timeout before the response starts,
  or a 5xx. 4xx responses, invalid output and over-long prompts are about the request, and do not
  count, so one bad input cannot shut everyone out.
- **States:**
  - **Closed.** Calls go through.
  - **Open.** After `BREAKER_FAILURES_TO_OPEN` (5) failures in a row, calls fail at once for
    `BREAKER_OPEN_SECONDS` (30), as `UNAVAILABLE` with `retry_after`.
  - **Half-open.** One trial call goes through while others still fail fast. Success closes the
    breaker; failure opens it for another period. A cancelled trial frees the slot.
  - `BREAKER_FAILURES_TO_OPEN=0` turns breakers off.
- **Jobs:**
  - **Background jobs** (analysis, scene, summary, title) that meet an open breaker are deferred
    until the trial time without spending an attempt (`queue.defer`). They wait as long as the
    service is down, at one claim per period each.
  - **Reply jobs** (voice lane) fail as before, so the learner sees an error quickly instead of a
    reply that never comes.
- **Visibility:** `/health/ready` lists breakers by the roles that use them, not by address, and
  never fails because one is open. A model being down does not make the API unready.

## Live check (2026-12-15, `docs/pa3/evidence/injection1-breaker.log`)

The worker's analysis model was pointed at a port with nothing listening.
- **Conversation still worked.** Five learner turns were answered in 6.7–13.6 s, with thinking on.
  Scene-manager jobs on the working server kept succeeding.
- **The breaker opened.** The first reply's analysis spent its three attempts in 6 s and failed
  permanently. Two more failures opened the breaker; after that, every analysis and title job was
  deferred, each for about 30 s.
- **A trial failed.** A trial call failed while the service was still down, and the breaker opened
  again.
- **Recovery.** After a proxy brought the service back, the next trial succeeded, the breaker
  closed, and every deferred analysis completed within about 30 s.

## Consequences

- **Gap: failures before the breaker opens are lost.** They still spend attempts, and the first job
  failed for good. A longer backoff, or deferring from the first failure, would close the gap.
- **Gap: the API and the worker trip separately.** A shared breaker (for example in PostgreSQL)
  would need a store and is not justified for one learner.
- **Gap: a stream that stalls after its headers is not counted** (it times out above the
  transport).
- Tests: `tests/test_breaker.py`, with a fake clock and fake transports.

## Revision 2026-12-14: waiting from the first failure, and a limit

PA3 injection 1 lost one analysis: its three attempts were spent before the breaker opened.
- **From the first failure:** an analysis-lane job (feedback, summaries, titles, memory; not scene
  jobs, whose quick fallbacks such as the default voice the learner is waiting for) whose service is unreachable
  (`UNAVAILABLE`: a connection error or 5xx) is now also deferred without spending an attempt, for
  5 s, while breakers are on. Within a few failures the breaker opens and sets the wait itself.
  Timeouts still spend attempts: a request can be slow on its own.
- **A limit:** a background job stops waiting `BACKGROUND_WAIT_MAX_SECONDS` (default 1 h) after it
  was queued, then fails as before. This covers both kinds of wait, so a dead service, or a
  request that always gets a 5xx, cannot keep a job queued forever.
- **Recovery:** a reply whose analysis failed for good can be analysed again
  (`POST /turns/{id}/analysis/retry`, the "Try again" button). Only the current revision's failed
  run is replaced; it held no findings.
- Tests: `tests/test_breaker.py` (waiting and the limit), `tests/test_analysis.py` (retry).
