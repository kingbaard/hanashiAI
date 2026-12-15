"""Durable PostgreSQL job queue (TDD §5.2).

- ``enqueue`` participates in the caller's transaction and is deduplicated by ``dedupe_key``.
- ``claim`` atomically leases one due job in a lane with ``FOR UPDATE SKIP LOCKED``; a job
  whose lease expired (crashed worker) is claimable again, which is the restart recovery.
- ``complete``/``fail`` only succeed for the current lease owner, so a late worker whose
  lease was taken over cannot overwrite the new owner's outcome.
- A ``Hold`` makes background jobs give way while a reply is being prepared, when both use the
  same model server (``app.jobs.hold``): they are not claimed, and ``release`` puts back one
  that was already running.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Job

Lane = Literal["voice", "analysis", "scene"]


@dataclass(frozen=True)
class ClaimedJob:
    id: uuid.UUID
    kind: str
    lane: str
    attempts: int
    max_attempts: int
    payload: dict[str, Any]
    lease_owner: str
    # Time between becoming due and being claimed (queue wait telemetry, FR-116).
    wait_ms: int = 0
    # Seconds since the job was queued: bounds how long a background job waits out an outage.
    age_seconds: float = 0.0


@dataclass(frozen=True)
class Hold:
    """Jobs of ``kinds`` give way while a job of ``while_kinds`` is due or running.

    Bounded: a job due for longer than ``max_seconds`` no longer gives way, so background work
    is delayed but never starved. A reply waiting for its retry backoff, or left running by a
    crashed worker (expired lease), holds nothing.
    """

    kinds: tuple[str, ...]
    while_kinds: tuple[str, ...]
    max_seconds: float


NO_HOLD = Hold(kinds=(), while_kinds=(), max_seconds=0)


async def enqueue(
    db: AsyncSession,
    *,
    kind: str,
    lane: Lane,
    dedupe_key: str,
    payload: dict[str, Any],
    max_attempts: int,
    priority: int = 0,
) -> None:
    """Add a job unless one with the same dedupe key exists. Does not commit."""
    stmt = (
        insert(Job)
        .values(
            kind=kind,
            lane=lane,
            dedupe_key=dedupe_key,
            payload_json=payload,
            max_attempts=max_attempts,
            priority=priority,
        )
        .on_conflict_do_nothing(index_elements=["dedupe_key"])
    )
    await db.execute(stmt)
    await notify(db, lane)


JOBS_CHANNEL = "hanashi_jobs"


async def notify(db: AsyncSession, lane: Lane) -> None:
    """Wake idle workers of ``lane`` (ADR 005). Postgres delivers the notification only when the
    transaction commits, so a worker never wakes for a job it cannot see yet."""
    await db.execute(text("SELECT pg_notify(:channel, :lane)"), {"channel": JOBS_CHANNEL, "lane": lane})


_REPLY_PENDING = """
    SELECT 1 FROM jobs reply
    WHERE reply.lane = 'voice'
      AND reply.kind = ANY(CAST(:while_kinds AS text[]))
      AND ((reply.state = 'queued' AND reply.run_after <= now())
           OR (reply.state = 'running' AND reply.lease_until >= now()))
"""

_CLAIM_SQL = text(
    f"""
    UPDATE jobs SET state = 'running',
                    attempts = attempts + 1,
                    lease_owner = :owner,
                    lease_until = now() + make_interval(secs => CAST(:lease_seconds AS double precision)),
                    updated_at = now()
    WHERE id = (
        SELECT id FROM jobs
        WHERE lane = :lane
          AND ((state = 'queued' AND run_after <= now())
               OR (state = 'running' AND lease_until < now()))
          AND (kind <> ALL(CAST(:held_kinds AS text[]))
               OR run_after < now() - make_interval(secs => CAST(:max_hold AS double precision))
               OR NOT EXISTS ({_REPLY_PENDING}))
        ORDER BY priority DESC, run_after, created_at
        FOR UPDATE SKIP LOCKED
        LIMIT 1
    )
    RETURNING id, kind, lane, attempts, max_attempts, payload_json,
              GREATEST(0, (EXTRACT(EPOCH FROM (clock_timestamp() - run_after)) * 1000))::int AS wait_ms,
              EXTRACT(EPOCH FROM (clock_timestamp() - created_at))::float AS age_s
    """  # noqa: S608 - only a constant is interpolated
)


async def claim(
    db: AsyncSession, *, lane: Lane, owner: str, lease_seconds: int, hold: Hold = NO_HOLD
) -> ClaimedJob | None:
    row = (
        await db.execute(
            _CLAIM_SQL,
            {
                "lane": lane,
                "owner": owner,
                "lease_seconds": lease_seconds,
                "held_kinds": list(hold.kinds),
                "while_kinds": list(hold.while_kinds),
                "max_hold": hold.max_seconds,
            },
        )
    ).one_or_none()
    await db.commit()
    if row is None:
        return None
    return ClaimedJob(
        id=row.id,
        kind=row.kind,
        lane=row.lane,
        attempts=row.attempts,
        max_attempts=row.max_attempts,
        payload=row.payload_json,
        lease_owner=owner,
        wait_ms=row.wait_ms,
        age_seconds=row.age_s,
    )


async def reply_pending(db: AsyncSession, hold: Hold) -> bool:
    """Whether a reply is being prepared that jobs of ``hold.kinds`` should give way to."""
    sql = text(f"SELECT EXISTS ({_REPLY_PENDING})")
    return bool(await db.scalar(sql, {"while_kinds": list(hold.while_kinds)}))


async def release(db: AsyncSession, job: ClaimedJob) -> bool:
    """Put back a job stopped to let a reply through. It costs no attempt, and the job keeps its
    place in the queue (``run_after``), so the time it has given way keeps counting."""
    result = await db.execute(
        text(
            "UPDATE jobs SET state = 'queued', attempts = GREATEST(attempts - 1, 0), "
            "lease_owner = NULL, lease_until = NULL, updated_at = now() "
            "WHERE id = :id AND state = 'running' AND lease_owner = :owner"
        ),
        {"id": job.id, "owner": job.lease_owner},
    )
    await db.commit()
    return bool(result.rowcount)  # type: ignore[attr-defined]


async def defer(db: AsyncSession, job: ClaimedJob, *, seconds: float, error: str) -> bool:
    """Put back a background job whose service is unreachable or whose circuit breaker is open
    (ADR 040): it costs no attempt and runs again after ``seconds``. The runner stops deferring a
    job once it is ``background_wait_max_seconds`` old, so an outage cannot keep it forever."""
    result = await db.execute(
        text(
            "UPDATE jobs SET state = 'queued', attempts = GREATEST(attempts - 1, 0), last_error = :error, "
            "lease_owner = NULL, lease_until = NULL, "
            "run_after = now() + make_interval(secs => CAST(:delay AS double precision)), updated_at = now() "
            "WHERE id = :id AND state = 'running' AND lease_owner = :owner"
        ),
        {"id": job.id, "owner": job.lease_owner, "delay": max(1.0, seconds), "error": error[:2000]},
    )
    await db.commit()
    return bool(result.rowcount)  # type: ignore[attr-defined]


async def _wake_held(db: AsyncSession, job: ClaimedJob) -> None:
    """A voice job ended: workers holding background jobs for it look again at once."""
    if job.lane == "voice":
        await notify(db, "analysis")
        await notify(db, "scene")


async def complete(db: AsyncSession, job: ClaimedJob) -> bool:
    result = await db.execute(
        text(
            "UPDATE jobs SET state = 'succeeded', finished_at = now(), lease_until = NULL, "
            "last_error = NULL, updated_at = now() "
            "WHERE id = :id AND state = 'running' AND lease_owner = :owner"
        ),
        {"id": job.id, "owner": job.lease_owner},
    )
    await _wake_held(db, job)
    await db.commit()
    return bool(result.rowcount)  # type: ignore[attr-defined]


def backoff(attempts: int, base_seconds: float, cap_seconds: float = 60.0) -> timedelta:
    return timedelta(seconds=min(cap_seconds, base_seconds * 2 ** max(attempts - 1, 0)))


async def fail(
    db: AsyncSession, job: ClaimedJob, *, error: str, retryable: bool, base_seconds: float
) -> Literal["queued", "failed", "lost"]:
    """Requeue with exponential backoff while attempts remain, else mark failed.

    Returns ``lost`` when this worker no longer owns the lease (nothing was changed).
    """
    retry = retryable and job.attempts < job.max_attempts
    result = await db.execute(
        text(
            "UPDATE jobs SET state = :state, last_error = :error, lease_until = NULL, "
            "run_after = now() + make_interval(secs => CAST(:delay AS double precision)), "
            "updated_at = now(), finished_at = CASE WHEN CAST(:final AS boolean) THEN now() ELSE NULL END "
            "WHERE id = :id AND state = 'running' AND lease_owner = :owner"
        ),
        {
            "state": "queued" if retry else "failed",
            "error": error[:2000],
            "delay": backoff(job.attempts, base_seconds).total_seconds() if retry else 0.0,
            "final": not retry,
            "id": job.id,
            "owner": job.lease_owner,
        },
    )
    await _wake_held(db, job)
    await db.commit()
    if not result.rowcount:  # type: ignore[attr-defined]
        return "lost"
    return "queued" if retry else "failed"


async def requeue(db: AsyncSession, dedupe_key: str, *, succeeded: bool = False) -> bool:
    """Make a permanently failed job runnable again with a fresh attempt budget; with
    ``succeeded``, also one that finished (its result was discarded on request, ADR 016).

    Used by learner-initiated retries. Only finished jobs change, so repeating the retry
    while the job is queued/running/succeeded is a no-op (no duplicate work). Does not commit.
    """
    result = await db.execute(
        text(
            "UPDATE jobs SET state = 'queued', attempts = 0, run_after = now(), last_error = NULL, "
            "finished_at = NULL, lease_owner = NULL, lease_until = NULL, updated_at = now() "
            "WHERE dedupe_key = :key AND state = ANY(CAST(:states AS text[]))"
        ),
        {"key": dedupe_key, "states": ["failed", "succeeded"] if succeeded else ["failed"]},
    )
    changed = bool(getattr(result, "rowcount", 0))
    if changed:
        lane = await db.scalar(text("SELECT lane FROM jobs WHERE dedupe_key = :key"), {"key": dedupe_key})
        if lane in ("voice", "analysis", "scene"):
            await notify(db, lane)
    return changed
