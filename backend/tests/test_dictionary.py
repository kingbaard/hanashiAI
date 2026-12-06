"""M5: JMdict import and lookups, tokenization/furigana, dictionary and token endpoints."""

import socket
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.core.settings import Settings
from app.providers.errors import ProviderError
from app.providers.jmdict import JmdictDictionaryProvider, import_jmdict
from app.providers.registry import build_providers
from app.text.tokens import furigana, words
from tests.conftest import TRUSTED_ORIGIN, drain, make_settings

SAMPLE = Path(__file__).parent / "data" / "jmdict_sample.xml"
REAL_DB = Path(__file__).resolve().parents[2] / ".data" / "dictionary" / "jmdict.sqlite"


@pytest.fixture(scope="module")
def sample_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("jmdict") / "jmdict.sqlite"
    import_jmdict(SAMPLE, path)
    return path


@pytest.fixture(scope="module")
def jmdict(sample_db: Path) -> JmdictDictionaryProvider:
    return JmdictDictionaryProvider(sample_db)


def glosses(candidate: Any) -> list[str]:
    return [g for s in candidate.senses for g in s.glosses]


# --------------------------------------------------------------------------- importer


def test_import_records_version_checksum_and_tag_descriptions(tmp_path: Path) -> None:
    result = import_jmdict(SAMPLE, tmp_path / "d.sqlite")
    assert (result.dataset_version, result.entries) == ("2026-01-02", 9)
    assert len(result.source_sha256) == 64
    version = JmdictDictionaryProvider(tmp_path / "d.sqlite").get_version()
    assert (version.dataset_version, version.source_sha256, version.is_fixture) == (
        "2026-01-02",
        result.source_sha256,
        False,
    )
    assert "Electronic Dictionary Research and Development Group" in version.attribution
    assert version.license_url.startswith("https://www.edrdg.org/")
    assert not (tmp_path / "d.importing").exists()


def test_failed_import_keeps_the_previous_dictionary(tmp_path: Path) -> None:
    target = tmp_path / "d.sqlite"
    import_jmdict(SAMPLE, target)
    broken = tmp_path / "broken.xml"
    broken.write_text(SAMPLE.read_text().replace("</JMdict>", "<entry>"))
    with pytest.raises(Exception):  # noqa: B017 - any parse error
        import_jmdict(broken, target)
    assert JmdictDictionaryProvider(target).get_version().dataset_version == "2026-01-02"


def test_not_a_jmdict_database_is_rejected(tmp_path: Path) -> None:
    import sqlite3

    other = tmp_path / "other.sqlite"
    sqlite3.connect(other).execute("CREATE TABLE meta (key TEXT, value TEXT)").connection.commit()
    with pytest.raises(ValueError):
        JmdictDictionaryProvider(other)
    with pytest.raises(FileNotFoundError):
        JmdictDictionaryProvider(tmp_path / "missing.sqlite")


# ----------------------------------------------------------------------------- lookups


def test_inflected_word_resolves_to_its_lemma(jmdict: JmdictDictionaryProvider) -> None:
    """FR-073 / AT-03: 食べました (surface 食べ) -> 食べる."""
    first = jmdict.lookup(surface="食べ", lemma="食べる", reading="タベ")[0]
    assert (first.entry_id, first.writing, first.reading, first.match_type) == (
        "jmdict:1000001",
        "食べる",
        "たべる",
        "lemma",
    )
    assert glosses(first) == ["to eat", "to live on (e.g. a salary)"]  # sense order kept
    assert first.senses[0].part_of_speech == ("Ichidan verb", "transitive verb")


def test_lemma_of_an_inflected_token_outranks_a_homograph_of_its_stem(
    jmdict: JmdictDictionaryProvider,
) -> None:
    candidates = jmdict.lookup(surface="見", lemma="見る", reading="ミ")
    assert [c.writing for c in candidates] == ["見る", "見"]


def test_ambiguous_kana_returns_every_reading_match(jmdict: JmdictDictionaryProvider) -> None:
    """FR-051 / AT-04: はし is not resolved to one meaning."""
    candidates = jmdict.lookup(surface="はし", lemma="はし", reading="ハシ")
    assert {c.writing for c in candidates} == {"橋", "箸", "嘴"}
    assert all(c.match_type == "reading" and c.reading == "はし" for c in candidates)
    assert candidates[-1].writing == "嘴"  # common words first; nothing dropped


def test_reading_restrictions_and_sense_restrictions(jmdict: JmdictDictionaryProvider) -> None:
    """FR-074: a reading only pairs with its writings; restricted senses follow the reading."""
    jozu = jmdict.lookup(surface="上手", reading="じょうず")[0]
    assert (jozu.writing, jozu.reading) == ("上手", "じょうず")
    assert glosses(jozu) == ["skill", "flattery"]
    uwate = jmdict.lookup(surface="上手", reading="うわて")[0]
    assert glosses(uwate) == ["upper part", "flattery"]
    assert uwate.senses[0].part_of_speech == ("noun (common) (futsuumeishi)",)  # inherited
    kana_only = jmdict.lookup(surface="ジョーズ")[0]
    assert (kana_only.writing, kana_only.reading) == (None, "ジョーズ")
    flattery = jozu.senses[-1]
    assert (flattery.sense_index, flattery.usage_tags) == (3, ("colloquial", "Kansai-ben", "test note"))


def test_unknown_word_is_an_explicit_empty_result(jmdict: JmdictDictionaryProvider) -> None:
    assert jmdict.lookup(surface="存在しない語") == []
    assert jmdict.get_entry("jmdict:999") is None
    assert jmdict.get_entry("fixture:taberu") is None
    assert jmdict.get_entry("jmdict:1 OR 1=1") is None


def test_get_entry_has_every_writing_reading_and_sense(jmdict: JmdictDictionaryProvider) -> None:
    entry = jmdict.get_entry("jmdict:1000008")
    assert entry is not None
    assert entry.writings == ("上手",)
    assert entry.readings == ("じょうず", "うわて", "ジョーズ")
    assert [s.sense_index for s in entry.senses] == [1, 2, 3]


def test_search_japanese_english_and_hostile_input(jmdict: JmdictDictionaryProvider) -> None:
    """FR-052: kanji, kana (exact then prefix) and English."""
    assert [c.writing for c in jmdict.search("映画", language="ja")] == ["映画"]
    assert jmdict.search("たべ", language="ja")[0].writing == "食べる"
    assert jmdict.search("たべ", language="ja")[0].match_type == "reading"
    assert [c.writing for c in jmdict.search("eat", language="en")] == ["食べる"]
    assert {c.writing for c in jmdict.search("film", language="en")} == {"映画"}
    for hostile in ['" OR "', "100%", "_", "*", "NEAR(a b)", "'; DROP TABLE kanji; --"]:
        jmdict.search(hostile, language="en")
        jmdict.search(hostile, language="ja")
    assert jmdict.search("%", language="ja") == []  # LIKE wildcards are literal
    assert jmdict.search("  ", language="en") == []


def test_lookups_never_use_the_network(
    jmdict: JmdictDictionaryProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AT-10: works with third-party dictionary sites (and every other host) unreachable."""

    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("network access during a dictionary lookup")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    assert jmdict.lookup(surface="映画")[0].reading == "えいが"
    assert jmdict.search("bridge", language="en")[0].writing == "橋"


# ----------------------------------------------------------------- configuration


def test_jmdict_provider_configuration(tmp_path: Path, sample_db: Path) -> None:
    def settings(**kw: object) -> Settings:
        return make_settings(tmp_path, dictionary_provider="jmdict", **kw)

    assert build_providers(settings(jmdict_db_path=sample_db)).dictionary.get_version().dataset_version == (
        "2026-01-02"
    )
    assert build_providers(settings(jmdict_db_path=sample_db, jmdict_version="2026-01-02"))
    for bad in (
        settings(),
        settings(jmdict_db_path=tmp_path / "missing.sqlite"),
        settings(jmdict_db_path=sample_db, jmdict_version="2025-01-01"),  # pinned release differs
    ):
        with pytest.raises(ProviderError) as exc:
            build_providers(bad)
        assert exc.value.code.value == "configuration_error"


# ----------------------------------------------------------------- tokens / furigana


def test_words_group_inflections_and_keep_code_point_offsets() -> None:
    text = "😀昨日、友達と映画を見ました。食べませんでした。"
    found = words(text)
    for w in found:
        assert text[w.start_cp : w.end_cp] == w.surface  # Python str indexing is by code point
        assert "".join(r.text for r in w.ruby) == w.surface
    by_surface = {w.surface: w for w in found}
    assert by_surface["😀"].start_cp == 0 and not by_surface["😀"].lookup
    assert by_surface["昨日"].start_cp == 1  # the emoji is one code point (two UTF-16 units)
    assert (by_surface["見ました"].lemma, by_surface["見ました"].reading) == ("見る", "みました")
    assert by_surface["食べませんでした"].lemma == "食べる"
    assert not by_surface["。"].lookup and not by_surface["、"].lookup
    assert [(r.text, r.reading) for r in by_surface["食べませんでした"].ruby[:2]] == [
        ("食", "た"),
        ("べ", None),
    ]


def test_long_compounds_carry_their_short_units() -> None:
    (word, *_) = words("取り扱い説明書")
    assert [c[0] for c in word.parts[0].components] == ["取り扱い", "説明", "書"]


@pytest.mark.parametrize(
    ("surface", "reading", "expected"),
    [
        ("映画", "えいが", [("映画", "えいが")]),
        ("食べ", "たべ", [("食", "た"), ("べ", None)]),
        ("取り扱い", "とりあつかい", [("取", "と"), ("り", None), ("扱", "あつか"), ("い", None)]),
        ("たべ", "たべ", [("たべ", None)]),
        ("マンション", "まんしょん", [("マンション", None)]),
        ("東京", "", [("東京", None)]),  # unknown reading: no guess
        ("お茶", "おちゃ", [("お", None), ("茶", "ちゃ")]),
        ("一ヶ月", "いっかげつ", [("一ヶ月", "いっかげつ")]),
        ("取り", "とった", [("取り", "とった")]),  # cannot align: whole-word reading
    ],
)
def test_furigana_only_over_kanji(surface: str, reading: str, expected: list[tuple[str, str | None]]) -> None:
    assert [(r.text, r.reading) for r in furigana(surface, reading)] == expected


# ----------------------------------------------------------------------- endpoints


async def test_dictionary_endpoints_with_jmdict(
    client_factory: Any, migrated_db_url: str, sample_db: Path
) -> None:
    async with client_factory(
        database_url=migrated_db_url, dictionary_provider="jmdict", jmdict_db_path=sample_db
    ) as api:
        r = await api.get("/api/v1/dictionary/lookup", params={"surface": "食べ", "lemma": "食べる"})
        assert r.status_code == 200
        body = r.json()
        assert body["candidates"][0]["writing"] == "食べる" and body["ambiguous"] is False
        assert body["provenance"]["name"] == "JMdict (English)"

        hashi = (await api.get("/api/v1/dictionary/lookup", params={"surface": "はし"})).json()
        assert hashi["ambiguous"] is True and len(hashi["candidates"]) == 3

        missing = (await api.get("/api/v1/dictionary/lookup", params={"surface": "ぬぬぬ"})).json()
        assert (missing["candidates"], missing["ambiguous"]) == ([], False)

        search = (await api.get("/api/v1/dictionary/search", params={"q": "bridge"})).json()
        assert search["language"] == "en" and search["candidates"][0]["writing"] == "橋"
        assert (await api.get("/api/v1/dictionary/search", params={"q": "えいが"})).json()["language"] == "ja"

        entry = await api.get("/api/v1/dictionary/entries/jmdict:1000007")
        assert entry.status_code == 200 and entry.json()["entry"]["readings"] == ["えいが"]
        gone = await api.get("/api/v1/dictionary/entries/jmdict:42")
        assert gone.status_code == 404 and gone.json()["error"]["code"] == "entry_not_found"

        version = (await api.get("/api/v1/dictionary/version")).json()
        assert version["dataset_version"] == "2026-01-02" and version["upstream_url"].startswith("https://")

        for params in ({}, {"surface": ""}, {"surface": "あ" * 101}):
            assert (await api.get("/api/v1/dictionary/lookup", params=params)).status_code == 422
        assert (await api.get("/api/v1/dictionary/search", params={"q": "x", "limit": 99})).status_code == 422


async def test_fake_dictionary_is_labelled_as_a_fixture(api: httpx.AsyncClient) -> None:
    version = (await api.get("/api/v1/dictionary/version")).json()
    assert version["is_fixture"] is True and "NOT JMdict" in version["name"]


async def _typed_turn(api: httpx.AsyncClient, sid: str, text: str) -> str:
    r = await api.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": str(uuid.uuid4()), "text": text},
        headers={"Idempotency-Key": f"key-{uuid.uuid4()}", "Origin": TRUSTED_ORIGIN},
    )
    return str(r.json()["turn"]["id"])


async def test_turn_tokens_follow_the_transcript_revision(api: httpx.AsyncClient, job_ctx: Any) -> None:
    """FR-075 / AT-05: annotations belong to one exact revision; an edit gives new spans."""
    sid = str((await api.post("/api/v1/sessions", json={"scenario": "free_conversation"})).json()["id"])
    tid = await _typed_turn(api, sid, "友達に映画を見ました。")
    first = (await api.get(f"/api/v1/turns/{tid}/tokens")).json()
    assert (first["revision_no"], first["current"]) == (1, True)
    assert [w["surface"] for w in first["words"]] == ["友達", "に", "映画", "を", "見ました", "。"]
    assert first["words"][2]["ruby"] == [{"text": "映画", "reading": "えいが"}]

    edit = {"action": "edit", "expected_revision_no": 1, "text": "😀友達と映画を見ました。"}
    assert (await api.patch(f"/api/v1/turns/{tid}/transcript", json=edit)).status_code == 200
    current = (await api.get(f"/api/v1/turns/{tid}/tokens")).json()
    assert (current["revision_no"], current["current"], current["text"]) == (2, True, edit["text"])
    eiga = next(w for w in current["words"] if w["surface"] == "映画")
    assert (eiga["start_cp"], eiga["end_cp"]) == (4, 6)  # shifted by the non-BMP emoji: one code point

    old = (await api.get(f"/api/v1/turns/{tid}/tokens", params={"revision_no": 1})).json()
    assert (old["revision_no"], old["current"]) == (1, False)
    missing = await api.get(f"/api/v1/turns/{tid}/tokens", params={"revision_no": 9})
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "unknown_revision"

    await drain(job_ctx, "voice")
    reply_id = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"][1]["id"]
    reply = (await api.get(f"/api/v1/turns/{reply_id}/tokens")).json()
    assert reply["revision_no"] is None and reply["words"]
    assert (await api.get(f"/api/v1/turns/{uuid.uuid4()}/tokens")).status_code == 404


@pytest.mark.skipif(not REAL_DB.is_file(), reason="imported JMdict not present (scripts/import_jmdict.py)")
def test_prd_acceptance_cases_against_the_real_jmdict() -> None:
    """AT-03, AT-04, FR-031 on the imported EDRDG data (skipped in CI without the file)."""
    real = JmdictDictionaryProvider(REAL_DB)
    taberu = real.lookup(surface="食べ", lemma="食べる", reading="タベ")[0]
    assert taberu.writing == "食べる" and "to eat" in glosses(taberu)
    hashi = real.lookup(surface="はし", lemma="はし", reading="ハシ")
    assert {"橋", "箸", "端"} <= {c.writing for c in hashi}
    eiga = real.lookup(surface="映画", lemma="映画", reading="エイガ")[0]
    assert eiga.reading == "えいが" and "movie" in glosses(eiga)
    assert any("apartment" in g for g in glosses(real.lookup(surface="マンション")[0]))
