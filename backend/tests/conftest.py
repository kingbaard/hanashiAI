"""Shared fixtures.

PostgreSQL comes from ``TEST_DATABASE_URL`` (CI / Docker) or, if unset, an embedded
server started by the ``pgserver`` dev dependency. Set ``HANASHI_REQUIRE_DB=1`` to make
an unavailable database a test *failure* instead of a skip (CI does this).
"""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any, Literal

import httpx
import psycopg
import pytest
from alembic import command
from psycopg import sql

from app.core.settings import Settings
from app.db.session import alembic_config
from app.main import create_app

# The embedded Postgres logs at interpreter exit, after pytest closed the captured
# stream used by the app's JSON handler; don't print tracebacks for that.
logging.raiseExceptions = False

UNREACHABLE_DB = "postgresql+psycopg://nobody:wrong@127.0.0.1:1/nothing?connect_timeout=1"


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    audio = tmp_path / "audio"
    audio.mkdir(exist_ok=True)
    values: dict[str, object] = {
        "app_env": "test",
        "database_url": UNREACHABLE_DB,
        "audio_storage_dir": audio,
        "worker_heartbeat_path": tmp_path / "heartbeat",
        "worker_poll_interval_seconds": 0.05,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _to_psycopg_url(url: str) -> str:
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


@pytest.fixture(scope="session")
def admin_db_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """A SQLAlchemy URL for a server where the tests may create databases."""
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        yield _to_psycopg_url(url)
        return
    try:
        import pgserver

        server = pgserver.get_server(tmp_path_factory.mktemp("pg"), cleanup_mode="stop")  # type: ignore[attr-defined]
    except Exception as exc:
        if os.environ.get("HANASHI_REQUIRE_DB") == "1":
            raise
        pytest.skip(f"PostgreSQL unavailable: {type(exc).__name__}")
    yield _to_psycopg_url(server.get_uri())


def _libpq(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def _replace_dbname(url: str, dbname: str) -> str:
    base, _, query = url.partition("?")
    head, _, _old = base.rpartition("/")
    return f"{head}/{dbname}" + (f"?{query}" if query else "")


@pytest.fixture
def empty_db_url(admin_db_url: str) -> Iterator[str]:
    """A brand-new, empty database (simulates an empty Postgres volume)."""
    name = f"hanashi_test_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(_libpq(admin_db_url), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        yield _replace_dbname(admin_db_url, name)
    finally:
        with psycopg.connect(_libpq(admin_db_url), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture
def migrated_db_url(empty_db_url: str) -> str:
    command.upgrade(alembic_config(empty_db_url), "head")
    return empty_db_url


@pytest.fixture
async def client_factory(tmp_path: Path) -> AsyncIterator[object]:
    apps = []

    def factory(**overrides: object) -> httpx.AsyncClient:
        app = create_app(make_settings(tmp_path, **overrides))
        apps.append(app)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    yield factory
    for app in apps:
        await app.state.engine.dispose()


TRUSTED_ORIGIN = "http://localhost:8080"


@pytest.fixture
async def api(client_factory: Any, migrated_db_url: str) -> AsyncIterator[httpx.AsyncClient]:
    """Client against a freshly migrated DB that sends the app's own Origin, like a browser."""
    async with client_factory(database_url=migrated_db_url) as client:
        client.headers["Origin"] = TRUSTED_ORIGIN
        yield client


@pytest.fixture
async def job_ctx(tmp_path: Path, migrated_db_url: str) -> AsyncIterator[Any]:
    """Worker context (fake providers) on the same database as the ``api`` fixture."""
    from app.audio.store import FilesystemAudioStore
    from app.db.session import create_engine, create_sessionmaker
    from app.jobs.handlers import JobContext
    from app.providers.registry import build_providers

    settings = make_settings(tmp_path, database_url=migrated_db_url, job_retry_base_seconds=0.01)
    engine = create_engine(migrated_db_url)
    yield JobContext(
        settings=settings,
        providers=build_providers(settings),
        sessionmaker=create_sessionmaker(engine),
        audio_store=FilesystemAudioStore(settings.audio_storage_dir),
    )
    await engine.dispose()


async def drain(
    ctx: Any, lane: Literal["voice", "analysis", "scene"] = "voice", *, max_jobs: int = 50
) -> int:
    """Process due jobs in ``lane`` until none remain (waits briefly for short retry backoffs)."""
    import asyncio

    from app.jobs.runner import process_one

    processed = idle = 0
    while processed < max_jobs and idle < 20:
        if await process_one(ctx, lane=lane, owner=f"test-{lane}"):
            processed, idle = processed + 1, 0
        else:
            idle += 1
            await asyncio.sleep(0.01)
    return processed


# Stand-in wording for the off-by-default ADULT_CONTENT setting (ADR 021, 047). The real wording is
# kept out of the repository (``app/prompts/local_wording.py``); tests check only where it goes.
TEST_CLOSE_FRIEND_WORDING = "- (test) close-friend wording for the adult setting."
TEST_TOUCH_WORDING = "(test) touch wording for the adult setting."


@pytest.fixture(autouse=True)
def _local_wording(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    import json

    from app.prompts.local_wording import local_wording

    path = tmp_path_factory.getbasetemp() / "adult_content.test.json"
    if not path.exists():
        path.write_text(
            json.dumps({"close_friend": TEST_CLOSE_FRIEND_WORDING, "touch": TEST_TOUCH_WORDING}),
            encoding="utf-8",
        )
    monkeypatch.setenv("ADULT_CONTENT_FILE", str(path))
    local_wording.cache_clear()
    yield
    local_wording.cache_clear()
