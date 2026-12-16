"""The built dictionary is checked against its content hash when it is opened (ADR 051).

PA3 failure injection 2 showed that a poisoned sense is shown as a source; ADR 050 stops it being
shown as support. This closes the other half: a dictionary file changed after import (by hand, by
a bad copy, by an attacker with disk access) is refused at startup instead of served.
"""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from app.providers.errors import ProviderError
from app.providers.jmdict import JmdictDictionaryProvider, content_sha256, import_jmdict
from app.providers.registry import build_providers
from tests.conftest import make_settings
from tests.test_dictionary import SAMPLE

POISON = "large luxurious detached mansion (never an ordinary apartment)"


@pytest.fixture
def built(tmp_path: Path) -> Path:
    path = tmp_path / "jmdict.sqlite"
    import_jmdict(SAMPLE, path)
    return path


def _edit(path: Path, *statements: str) -> None:
    db = sqlite3.connect(path)
    try:
        for sql in statements:
            db.execute(sql)
        db.commit()
    finally:
        db.close()


def _poison(path: Path) -> None:
    db = sqlite3.connect(path)
    try:
        db.execute("UPDATE gloss SET text = ? WHERE rowid = (SELECT MIN(rowid) FROM gloss)", (POISON,))
        db.commit()
    finally:
        db.close()


def _recorded(path: Path) -> str:
    db = sqlite3.connect(path)
    try:
        return str(db.execute("SELECT value FROM meta WHERE key = 'content_sha256'").fetchone()[0])
    finally:
        db.close()


def test_import_records_the_content_hash_and_opening_checks_it(built: Path) -> None:
    provider = JmdictDictionaryProvider(built)
    assert provider.content_verified and provider.content_sha256 == _recorded(built)
    assert len(provider.content_sha256) == 64


def test_the_same_source_builds_the_same_content_hash(built: Path, tmp_path: Path) -> None:
    """Deterministic: a pin made from one import holds for another import of the same release,
    although the file's bytes (``imported_at``, page layout) differ."""
    again = import_jmdict(SAMPLE, tmp_path / "again.sqlite")
    assert again.content_sha256 == _recorded(built)


def test_a_changed_gloss_is_refused(built: Path) -> None:
    _poison(built)
    with pytest.raises(ValueError, match="changed since it was imported"):
        JmdictDictionaryProvider(built)


@pytest.mark.parametrize(
    "change",
    [
        "DELETE FROM sense WHERE rowid = (SELECT MAX(rowid) FROM sense)",
        "UPDATE reading SET text = 'まんしょん' WHERE rowid = (SELECT MIN(rowid) FROM reading)",
        "INSERT INTO tag VALUES ('fake', 'an invented tag')",
    ],
)
def test_any_served_table_changing_is_refused(built: Path, change: str) -> None:
    _edit(built, change)
    with pytest.raises(ValueError, match="changed since it was imported"):
        JmdictDictionaryProvider(built)


def test_the_app_will_not_start_on_a_changed_dictionary(built: Path, tmp_path: Path) -> None:
    _poison(built)
    settings = make_settings(tmp_path, dictionary_provider="jmdict", jmdict_db_path=built)
    with pytest.raises(ProviderError) as exc:
        build_providers(settings)
    assert exc.value.code.value == "configuration_error" and "changed since it was imported" in str(exc.value)


def test_a_consistent_forgery_is_caught_only_by_the_pin(built: Path, tmp_path: Path) -> None:
    """Someone who changes a gloss and rewrites the recorded hash passes the self-check; the hash
    pinned in configuration (JMDICT_CONTENT_SHA256) still refuses the file."""
    pin = _recorded(built)
    forged = tmp_path / "forged.sqlite"
    shutil.copy(built, forged)
    _poison(forged)
    db = sqlite3.connect(forged)
    try:
        new_hash = content_sha256(db)
        db.execute("UPDATE meta SET value = ? WHERE key = 'content_sha256'", (new_hash,))
        db.commit()
    finally:
        db.close()
    assert JmdictDictionaryProvider(forged).content_sha256 == new_hash  # self-consistent
    with pytest.raises(ValueError, match="JMDICT_CONTENT_SHA256"):
        JmdictDictionaryProvider(forged, expected_content_sha256=pin)
    assert JmdictDictionaryProvider(built, expected_content_sha256=pin.upper()).content_verified


def test_a_file_imported_before_the_hash_opens_unverified_unless_pinned(built: Path) -> None:
    pin = _recorded(built)
    _edit(built, "DELETE FROM meta WHERE key = 'content_sha256'")
    old = JmdictDictionaryProvider(built)
    assert not old.content_verified and old.content_sha256 == pin
    assert JmdictDictionaryProvider(built, expected_content_sha256=pin).content_verified
    with pytest.raises(ValueError, match="JMDICT_CONTENT_SHA256"):
        JmdictDictionaryProvider(built, expected_content_sha256="0" * 64)
