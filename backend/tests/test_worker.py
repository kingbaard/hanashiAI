from pathlib import Path

import pytest

from app import worker
from app.core.settings import get_settings
from app.db.session import create_engine
from tests.conftest import make_settings


def test_heartbeat_freshness(tmp_path: Path) -> None:
    hb = tmp_path / "hb"
    assert not worker.heartbeat_is_fresh(hb, 10)
    worker.write_heartbeat(hb)
    assert worker.heartbeat_is_fresh(hb, 10)
    hb.write_text("1.0")
    assert not worker.heartbeat_is_fresh(hb, 10)
    hb.write_text("garbage")
    assert not worker.heartbeat_is_fresh(hb, 10)


async def test_tick_without_database_writes_no_heartbeat(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    engine = create_engine(settings.database_url)
    try:
        assert await worker.tick(engine, settings) is False
    finally:
        await engine.dispose()
    assert not settings.worker_heartbeat_path.exists()


@pytest.mark.db
async def test_run_writes_heartbeat_and_stops(tmp_path: Path, migrated_db_url: str) -> None:
    import asyncio

    settings = make_settings(tmp_path, database_url=migrated_db_url)
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(settings, stop))
    for _ in range(100):
        if settings.worker_heartbeat_path.exists():
            break
        await asyncio.sleep(0.05)
    stop.set()
    await asyncio.wait_for(task, 5)
    assert worker.heartbeat_is_fresh(settings.worker_heartbeat_path, 10)


def test_check_heartbeat_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hb = tmp_path / "hb"
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u@h/db")
    monkeypatch.setenv("WORKER_HEARTBEAT_PATH", str(hb))
    get_settings.cache_clear()
    try:
        assert worker.main(["--check-heartbeat"]) == 1
        worker.write_heartbeat(hb)
        assert worker.main(["--check-heartbeat"]) == 0
    finally:
        get_settings.cache_clear()


def test_heartbeat_max_age_has_a_floor(tmp_path: Path) -> None:
    assert worker.heartbeat_max_age(make_settings(tmp_path, worker_poll_interval_seconds=0.1)) == 8.0
    assert worker.heartbeat_max_age(make_settings(tmp_path, worker_poll_interval_seconds=5)) == 20.0


@pytest.mark.db
async def test_running_worker_answers_a_submitted_turn(
    api: object, tmp_path: Path, migrated_db_url: str
) -> None:
    """The real worker loop (both lanes) picks up a turn submitted through the API."""
    import asyncio
    import uuid

    import httpx

    assert isinstance(api, httpx.AsyncClient)
    sid = (await api.post("/api/v1/sessions", json={"scenario": "travel"})).json()["id"]
    r = await api.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": str(uuid.uuid4()), "text": "駅はどこですか。"},
        headers={"Idempotency-Key": "worker-loop-key"},
    )
    tid = r.json()["turn"]["id"]

    settings = make_settings(tmp_path, database_url=migrated_db_url, worker_poll_interval_seconds=0.05)
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(settings, stop))
    try:
        for _ in range(200):
            events = (await api.get(f"/api/v1/turns/{tid}/events")).json()
            if events["done"]:
                break
            await asyncio.sleep(0.05)
    finally:
        stop.set()
        await asyncio.wait_for(task, 5)
    assert events["turn"]["status"] == "completed"
    assert events["reply"]["speaker"] == "assistant" and events["reply"]["text"]
