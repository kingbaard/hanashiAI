from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from tests.conftest import UNREACHABLE_DB

ClientFactory = Callable[..., httpx.AsyncClient]


async def test_live_needs_no_dependencies(client_factory: ClientFactory) -> None:
    async with client_factory() as client:
        r = await client.get("/health/live")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_ready_fails_without_database_and_does_not_leak_url(client_factory: ClientFactory) -> None:
    async with client_factory() as client:
        r = await client.get("/health/ready")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "not_ready"
    checks = {c["name"]: c for c in body["checks"]}
    assert checks["database"]["status"] == "failed"
    assert checks["dictionary"]["status"] == "ok"
    assert "wrong" not in r.text and "nobody" not in r.text  # credentials from UNREACHABLE_DB
    assert UNREACHABLE_DB not in r.text


@pytest.mark.db
async def test_ready_reports_unmigrated_schema(client_factory: ClientFactory, empty_db_url: str) -> None:
    async with client_factory(database_url=empty_db_url) as client:
        r = await client.get("/health/ready")
    assert r.status_code == 503
    checks = {c["name"]: c for c in r.json()["checks"]}
    assert checks["database"]["status"] == "ok"
    assert checks["migrations"]["status"] == "failed"
    assert "expected" in checks["migrations"]["detail"]


@pytest.mark.db
async def test_ready_ok_after_migrations(client_factory: ClientFactory, migrated_db_url: str) -> None:
    async with client_factory(database_url=migrated_db_url) as client:
        r = await client.get("/health/ready")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ready"
    assert {c["status"] for c in body["checks"]} == {"ok"}


@pytest.mark.db
async def test_ready_fails_when_audio_dir_missing(
    client_factory: ClientFactory, migrated_db_url: str, tmp_path: Path
) -> None:
    async with client_factory(database_url=migrated_db_url, audio_storage_dir=tmp_path / "nope") as client:
        r = await client.get("/health/ready")
    assert r.status_code == 503
    checks = {c["name"]: c for c in r.json()["checks"]}
    assert checks["audio_storage"]["status"] == "failed"


async def test_openapi_docs_disabled_in_production(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.main as main_mod
    from tests.conftest import make_settings
    from tests.test_settings import REAL

    # Real vendor adapters arrive in M2+, so stub the registry for this check only.
    monkeypatch.setattr(main_mod, "build_providers", lambda s: None)
    app = main_mod.create_app(make_settings(tmp_path, app_env="production", **REAL))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.get("/api/v1/openapi.json")).status_code == 404
        assert (await c.get("/api/v1/docs")).status_code == 404
        assert (await c.get("/health/live")).status_code == 200
    await app.state.engine.dispose()
