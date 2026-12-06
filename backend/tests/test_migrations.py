"""M0 exit test: ``alembic upgrade head`` works on an empty Postgres database."""

import psycopg
import pytest
from alembic import command

from app.db.session import alembic_config, alembic_heads


def _libpq(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


@pytest.mark.db
def test_upgrade_head_on_empty_database(empty_db_url: str) -> None:
    command.upgrade(alembic_config(empty_db_url), "head")
    with psycopg.connect(_libpq(empty_db_url)) as conn:
        versions = {r[0] for r in conn.execute("SELECT version_num FROM alembic_version")}
    assert versions == alembic_heads()


@pytest.mark.db
def test_upgrade_is_idempotent_and_downgrade_to_base(empty_db_url: str) -> None:
    cfg = alembic_config(empty_db_url)
    command.upgrade(cfg, "head")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


def test_single_migration_head() -> None:
    assert len(alembic_heads()) == 1


@pytest.mark.db
def test_m1_seeds_exactly_one_demo_user_with_profile(migrated_db_url: str) -> None:
    with psycopg.connect(_libpq(migrated_db_url)) as conn:
        rows = conn.execute(
            "SELECT u.is_demo, u.oidc_subject, p.skill_level FROM users u JOIN profiles p ON p.user_id = u.id"
        ).fetchall()
        assert rows == [(True, None, "beginner")]
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute("INSERT INTO users (is_demo) VALUES (true)")


@pytest.mark.db
def test_non_demo_users_need_identity(migrated_db_url: str) -> None:
    with psycopg.connect(_libpq(migrated_db_url)) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO users (is_demo) VALUES (false)")


@pytest.mark.db
def test_models_match_migrations(migrated_db_url: str) -> None:
    """Autogenerate finds no difference between SQLAlchemy models and the migrated schema."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from sqlalchemy import create_engine

    from app.db import models  # noqa: F401
    from app.db.base import Base

    engine = create_engine(migrated_db_url)
    try:
        with engine.connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    finally:
        engine.dispose()
    assert diff == []
