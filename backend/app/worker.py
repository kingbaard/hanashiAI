"""Background worker entrypoint: ``python -m app.worker``.

Runs separate worker loops for the ``voice`` lane (conversation replies) and the
``analysis`` lane, each with its own concurrency, so slow analysis cannot delay replies. When
both lanes use the same model server, analysis also gives way to replies (``app.jobs.hold``).
A heartbeat task writes a file for the container health check while the DB is reachable.

``python -m app.worker --check-heartbeat`` exits 0 only if the heartbeat is fresh.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import signal
import socket
import sys
import time
from pathlib import Path

import psycopg
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine

from app.audio.store import FilesystemAudioStore
from app.core.logging import configure_logging
from app.core.settings import Settings, get_settings
from app.db.session import create_engine, create_sessionmaker
from app.jobs.handlers import JobContext
from app.jobs.queue import JOBS_CHANNEL, Lane
from app.jobs.runner import process_one
from app.providers.registry import build_providers

log = logging.getLogger("hanashi.worker")


def write_heartbeat(path: Path) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(str(time.time()), encoding="ascii")
    tmp.replace(path)


def heartbeat_is_fresh(path: Path, max_age_seconds: float) -> bool:
    try:
        ts = float(path.read_text(encoding="ascii"))
    except (OSError, ValueError):
        return False
    return 0 <= time.time() - ts <= max_age_seconds


def heartbeat_max_age(settings: Settings) -> float:
    """The heartbeat loop writes at least every ``max(poll, 1 s)``; allow three misses plus slack."""
    return max(settings.worker_poll_interval_seconds, 1.0) * 3 + 5


async def tick(engine: AsyncEngine, settings: Settings) -> bool:
    """One loop iteration. Heartbeat is written only when the database is reachable."""
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - keep looping; health check will report
        log.warning("database unavailable", extra={"error": type(exc).__name__})
        return False
    write_heartbeat(settings.worker_heartbeat_path)
    return True


async def _lane_loop(
    ctx: JobContext, lane: Lane, owner: str, stop: asyncio.Event, wake: asyncio.Event | None = None
) -> None:
    """Claims jobs until none is due, then sleeps until woken by NOTIFY, the poll interval or stop."""
    wake = wake or asyncio.Event()
    while not stop.is_set():
        wake.clear()  # before claiming: a notification arriving meanwhile is not lost
        try:
            processed = await process_one(ctx, lane=lane, owner=owner)
        except Exception as exc:  # noqa: BLE001 - e.g. database briefly unavailable
            log.warning("worker loop error", extra={"lane": lane, "error": type(exc).__name__})
            processed = False
        if not processed:
            await _wait_any(stop, wake, seconds=ctx.settings.worker_poll_interval_seconds)


async def _wait_any(*events: asyncio.Event, seconds: float) -> None:
    waiters = [asyncio.create_task(e.wait()) for e in events]
    try:
        await asyncio.wait(waiters, timeout=seconds, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for w in waiters:
            w.cancel()


async def listen_for_jobs(
    database_url: str, wake: dict[Lane, asyncio.Event], stop: asyncio.Event, *, retry_seconds: float = 5.0
) -> None:
    """LISTEN for enqueued jobs and wake that lane's idle loops at once (ADR 005).

    Polling stays as the fallback: if this connection fails, jobs are still claimed every
    ``WORKER_POLL_INTERVAL_SECONDS``.
    """
    conninfo = make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)
    by_payload: dict[str, asyncio.Event] = {str(lane): event for lane, event in wake.items()}
    while not stop.is_set():
        try:
            async with await psycopg.AsyncConnection.connect(conninfo, autocommit=True) as conn:
                await conn.execute(f"LISTEN {JOBS_CHANNEL}")
                log.info("listening for job notifications")
                while not stop.is_set():
                    async for note in conn.notifies(timeout=1.0):
                        event = by_payload.get(note.payload)
                        if event is not None:
                            event.set()
        except Exception as exc:  # noqa: BLE001 - fall back to polling, retry later
            log.warning("job notifications unavailable", extra={"error": type(exc).__name__})
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), retry_seconds)


async def _heartbeat_loop(engine: AsyncEngine, settings: Settings, stop: asyncio.Event) -> None:
    while not stop.is_set():
        await tick(engine, settings)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), max(settings.worker_poll_interval_seconds, 1.0))


async def run(settings: Settings, stop: asyncio.Event) -> None:
    providers = build_providers(settings)  # fail fast on misconfiguration
    engine = create_engine(settings.database_url)
    ctx = JobContext(
        settings=settings,
        providers=providers,
        sessionmaker=create_sessionmaker(engine),
        audio_store=FilesystemAudioStore(settings.audio_storage_dir),
    )
    base = f"{socket.gethostname()}:{os.getpid()}"
    wake: dict[Lane, asyncio.Event] = {
        "voice": asyncio.Event(),
        "analysis": asyncio.Event(),
        "scene": asyncio.Event(),
    }
    tasks = [
        asyncio.create_task(_heartbeat_loop(engine, settings, stop)),
        asyncio.create_task(listen_for_jobs(settings.database_url, wake, stop)),
    ]
    lanes: tuple[tuple[Lane, int], ...] = (
        ("voice", settings.worker_voice_concurrency),
        ("analysis", settings.worker_analysis_concurrency),
        ("scene", settings.worker_scene_concurrency),
    )
    for lane, count in lanes:
        for i in range(count):
            tasks.append(asyncio.create_task(_lane_loop(ctx, lane, f"{base}:{lane}:{i}", stop, wake[lane])))
    log.info(
        "worker started",
        extra={
            "voice_concurrency": settings.worker_voice_concurrency,
            "analysis_concurrency": settings.worker_analysis_concurrency,
            "asr_model": f"{settings.asr_provider}/{settings.asr_model}",
            "conversation_model": f"{settings.conversation_provider}/{settings.conversation_model}",
            "tts_model": f"{settings.tts_provider}/{settings.tts_model} voice={settings.tts_voice}",
            "analysis_model": f"{settings.analysis_provider}/{settings.analysis_model}",
            "scene_manager_model": f"{settings.scene_manager_provider}/{settings.scene_manager_model}",
        },
    )
    try:
        await asyncio.gather(*tasks)
    finally:
        await engine.dispose()
        log.info("worker stopped")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.worker")
    parser.add_argument("--check-heartbeat", action="store_true")
    args = parser.parse_args(argv)
    settings = get_settings()
    if args.check_heartbeat:
        max_age = heartbeat_max_age(settings)
        return 0 if heartbeat_is_fresh(settings.worker_heartbeat_path, max_age) else 1

    configure_logging(settings.log_level)
    stop = asyncio.Event()

    async def _main() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        await run(settings, stop)

    asyncio.run(_main())
    return 0


if __name__ == "__main__":
    sys.exit(main())
