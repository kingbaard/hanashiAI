"""JMdict (EDRDG) dictionary: offline importer and local SQLite ``DictionaryProvider`` (M5, ADR 006).

The importer turns the official ``JMdict_e.gz`` into a read-only SQLite file that records the
release date, the SHA-256 of the source file, and a SHA-256 of the content it built
(``content_sha256``, ADR 051). The provider recomputes the content hash when it opens the file
and refuses one that does not match, or that does not match ``JMDICT_CONTENT_SHA256`` when that
is set. It only reads the file: lookups never touch the network or a language model (FR-070,
FR-072, AT-10).

Results keep JMdict's own structure (FR-074): sense order, every writing and reading,
reading restrictions, part-of-speech and usage tags, and the entry sequence number as the
stable ID (``jmdict:<ent_seq>``). Ranking only orders candidates; it never drops a match, and
choosing between homographs from context is left to the learner (FR-051, AT-04).
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import sqlite3
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

from app.providers.types import DictionaryCandidate, DictionaryEntry, DictionaryProvenance, DictionarySense

MatchType = Literal["surface", "lemma", "reading", "english"]

PROVIDER = "jmdict"
ID_PREFIX = "jmdict:"
SCHEMA_VERSION = "2"
SOURCE_URL = "http://ftp.edrdg.org/pub/Nihongo/JMdict_e.gz"
LICENSE_NAME = "Creative Commons Attribution-ShareAlike 4.0 (EDRDG licence)"
LICENSE_URL = "https://www.edrdg.org/edrdg/licence.html"
ATTRIBUTION = (
    "This application uses the JMdict dictionary files. These files are the property of the "
    "Electronic Dictionary Research and Development Group, and are used in conformance with the "
    "Group's licence."
)
PROJECT_URL = "https://www.edrdg.org/wiki/index.php/JMdict-EDICT_Dictionary_Project"
# Priority tags that make an entry "common" in JMdict's own definition.
COMMON_TAGS = {"news1", "ichi1", "spec1", "spec2", "gai1"}

_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE tag (code TEXT PRIMARY KEY, description TEXT NOT NULL);
CREATE TABLE entry (id INTEGER PRIMARY KEY, rank INTEGER NOT NULL);
CREATE TABLE kanji (entry_id INTEGER NOT NULL, ord INTEGER NOT NULL, text TEXT NOT NULL,
                    common INTEGER NOT NULL, PRIMARY KEY (entry_id, ord));
CREATE TABLE reading (entry_id INTEGER NOT NULL, ord INTEGER NOT NULL, text TEXT NOT NULL,
                      common INTEGER NOT NULL, no_kanji INTEGER NOT NULL, restr TEXT NOT NULL,
                      PRIMARY KEY (entry_id, ord));
CREATE TABLE sense (entry_id INTEGER NOT NULL, ord INTEGER NOT NULL, pos TEXT NOT NULL,
                    misc TEXT NOT NULL, field TEXT NOT NULL, dial TEXT NOT NULL, info TEXT,
                    stagk TEXT NOT NULL, stagr TEXT NOT NULL, PRIMARY KEY (entry_id, ord));
CREATE TABLE gloss (entry_id INTEGER NOT NULL, sense_ord INTEGER NOT NULL, ord INTEGER NOT NULL,
                    text TEXT NOT NULL, PRIMARY KEY (entry_id, sense_ord, ord));
CREATE VIRTUAL TABLE gloss_fts USING fts5(text, entry_id UNINDEXED, position UNINDEXED,
                                       tokenize = 'porter unicode61');
"""
_INDEXES = """
CREATE INDEX ix_kanji_text ON kanji (text);
CREATE INDEX ix_reading_text ON reading (text);
"""

# What the provider serves, in a fixed order, for the content hash (ADR 051). ``meta`` holds the
# hash itself, and ``gloss_fts`` is an index rebuilt from ``gloss``: neither is hashed.
_HASHED = (
    ("tag", "code"),
    ("entry", "id"),
    ("kanji", "entry_id, ord"),
    ("reading", "entry_id, ord"),
    ("sense", "entry_id, ord"),
    ("gloss", "entry_id, sense_ord, ord"),
)

_ENTITY = re.compile(r'<!ENTITY\s+([\w-]+)\s+"([^"]*)">')
_CREATED = re.compile(r"<!-- JMdict created: (\d{4}-\d{2}-\d{2}) -->")
_NF = re.compile(r"nf(\d\d)")


# ------------------------------------------------------------------------------- import


@dataclass(frozen=True)
class ImportResult:
    path: Path
    dataset_version: str
    source_sha256: str
    content_sha256: str
    entries: int


def content_sha256(db: sqlite3.Connection) -> str:
    """SHA-256 of every row the provider serves, table by table in key order (ADR 051). The same
    content gives the same hash whatever SQLite did to the file's pages."""
    digest = hashlib.sha256()
    for table, order in _HASHED:
        digest.update(f"\x00{table}\x00".encode())
        for row in db.execute(f"SELECT * FROM {table} ORDER BY {order}"):  # noqa: S608 (constants)
            digest.update(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode())
            digest.update(b"\n")
    return digest.hexdigest()


def _rank(priorities: list[str]) -> int:
    """Lower is more common: common entries first, then by JMdict word-frequency band (nfXX)."""
    common = 0 if COMMON_TAGS.intersection(priorities) else 1
    bands = [int(m.group(1)) for p in priorities if (m := _NF.fullmatch(p))]
    return common * 100 + (min(bands) if bands else 49)


def import_jmdict(source: Path, target: Path) -> ImportResult:
    """Builds ``target`` from a JMdict XML file (``.gz`` or plain). Writes to a temporary file
    and renames it at the end, so a failed import never leaves a half-built dictionary."""
    raw = source.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    xml = gzip.decompress(raw) if source.suffix == ".gz" else raw
    head = xml[:200_000].decode("utf-8", "replace")
    created = _CREATED.search(head)
    version = created.group(1) if created else "unknown"
    # JMdict codes its tags as entities (&n; = "noun (common) ..."): keep the short code, and
    # the description in its own table.
    descriptions = dict(_ENTITY.findall(head))
    code_of = {desc: code for code, desc in descriptions.items()}

    tmp = target.with_suffix(".importing")
    tmp.unlink(missing_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(tmp)
    try:
        db.executescript(_SCHEMA)
        db.executemany("INSERT INTO tag VALUES (?, ?)", descriptions.items())
        count = 0
        for element in _entries(xml):
            _insert_entry(db, element, code_of)
            count += 1
        db.executescript(_INDEXES)
        content = content_sha256(db)
        meta = {
            "provider": PROVIDER,
            "schema_version": SCHEMA_VERSION,
            "dataset_version": version,
            "source_url": SOURCE_URL,
            "source_sha256": digest,
            "content_sha256": content,
            "imported_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "entries": str(count),
        }
        db.executemany("INSERT INTO meta VALUES (?, ?)", meta.items())
        db.commit()
        db.execute("VACUUM")
    finally:
        db.close()
    tmp.replace(target)
    return ImportResult(
        path=target, dataset_version=version, source_sha256=digest, content_sha256=content, entries=count
    )


def _entries(xml: bytes) -> Iterator[ET.Element]:
    parser: ET.XMLPullParser[ET.Element] = ET.XMLPullParser(events=("end",))
    step = 1 << 20
    for start in range(0, len(xml), step):
        parser.feed(xml[start : start + step])
        for event in parser.read_events():
            _, element = cast(tuple[str, ET.Element], event)  # "end" events carry an element
            if isinstance(element, ET.Element) and element.tag == "entry":
                yield element
                element.clear()
    parser.close()


def _texts(parent: ET.Element, tag: str, code_of: dict[str, str] | None = None) -> list[str]:
    values = [(e.text or "").strip() for e in parent.findall(tag)]
    return [code_of.get(v, v) for v in values] if code_of is not None else values


def _insert_entry(db: sqlite3.Connection, entry: ET.Element, code_of: dict[str, str]) -> None:
    entry_id = int(entry.findtext("ent_seq") or 0)
    priorities: list[str] = []
    for ord_, k in enumerate(entry.findall("k_ele")):
        pri = _texts(k, "ke_pri")
        priorities += pri
        db.execute(
            "INSERT INTO kanji VALUES (?, ?, ?, ?)",
            (entry_id, ord_, k.findtext("keb"), int(bool(COMMON_TAGS.intersection(pri)))),
        )
    for ord_, r in enumerate(entry.findall("r_ele")):
        pri = _texts(r, "re_pri")
        priorities += pri
        db.execute(
            "INSERT INTO reading VALUES (?, ?, ?, ?, ?, ?)",
            (
                entry_id,
                ord_,
                r.findtext("reb"),
                int(bool(COMMON_TAGS.intersection(pri))),
                int(r.find("re_nokanji") is not None),
                json.dumps(_texts(r, "re_restr"), ensure_ascii=False),
            ),
        )
    pos: list[str] = []
    for ord_, s in enumerate(entry.findall("sense")):
        pos = _texts(s, "pos", code_of) or pos  # JMdict: an empty <pos> repeats the previous one
        db.execute(
            "INSERT INTO sense VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                entry_id,
                ord_,
                json.dumps(pos),
                json.dumps(_texts(s, "misc", code_of)),
                json.dumps(_texts(s, "field", code_of)),
                json.dumps(_texts(s, "dial", code_of)),
                "; ".join(_texts(s, "s_inf")) or None,
                json.dumps(_texts(s, "stagk"), ensure_ascii=False),
                json.dumps(_texts(s, "stagr"), ensure_ascii=False),
            ),
        )
        for g_ord, gloss in enumerate(_texts(s, "gloss")):
            db.execute("INSERT INTO gloss VALUES (?, ?, ?, ?)", (entry_id, ord_, g_ord, gloss))
            db.execute(
                "INSERT INTO gloss_fts (text, entry_id, position) VALUES (?, ?, ?)",
                (gloss, entry_id, ord_ * 100 + g_ord),
            )
    db.execute("INSERT INTO entry VALUES (?, ?)", (entry_id, _rank(priorities)))


# ------------------------------------------------------------------------------ provider


def katakana_to_hiragana(text: str) -> str:
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)


def has_japanese(text: str) -> bool:
    return any("぀" <= c <= "ヿ" or "㐀" <= c <= "鿿" or "豈" <= c <= "﫿" for c in text)


@dataclass
class _Entry:
    id: int
    rank: int
    kanji: list[tuple[str, bool]]  # (text, common), JMdict order
    readings: list[tuple[str, bool, bool, list[str]]]  # (text, common, no_kanji, restr)
    senses: list[dict[str, Any]]


class JmdictDictionaryProvider:
    """Read-only lookups in the imported SQLite file (one short-lived connection per call)."""

    def __init__(self, path: Path, *, expected_content_sha256: str | None = None) -> None:
        """Refuses a file whose content does not hash to the ``content_sha256`` it recorded at
        import, or to ``expected_content_sha256`` when given (ADR 051). A file imported before
        the hash was recorded is accepted, with ``content_verified`` False, unless a hash is
        expected."""
        if not path.is_file():
            raise FileNotFoundError(f"JMdict database not found: {path} (run scripts/import_jmdict.py)")
        self._uri = f"file:{path}?mode=ro&immutable=1"
        try:
            with self._connect() as db:
                meta = dict(db.execute("SELECT key, value FROM meta").fetchall())
                self._tags = dict(db.execute("SELECT code, description FROM tag").fetchall())
                if meta.get("provider") == PROVIDER and meta.get("schema_version") == SCHEMA_VERSION:
                    self.content_sha256 = content_sha256(db)
        except sqlite3.Error as exc:
            raise ValueError(f"{path} is not a JMdict database: {exc}") from None
        if meta.get("provider") != PROVIDER or meta.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(f"{path} is not a JMdict database of schema version {SCHEMA_VERSION}")
        recorded = meta.get("content_sha256")
        if recorded is not None and recorded != self.content_sha256:
            raise ValueError(
                f"{path} has been changed since it was imported: its content hashes to "
                f"{self.content_sha256}, not the recorded {recorded} (import it again)"
            )
        expected = expected_content_sha256.lower() if expected_content_sha256 else None
        if expected is not None and expected != self.content_sha256:
            raise ValueError(
                f"{path} content hashes to {self.content_sha256}, not JMDICT_CONTENT_SHA256={expected}"
            )
        self.content_verified = recorded is not None or expected is not None
        self._meta = meta

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._uri, uri=True, check_same_thread=False)

    # -- DictionaryProvider

    def get_version(self) -> DictionaryProvenance:
        return DictionaryProvenance(
            name="JMdict (English)",
            dataset_version=self._meta["dataset_version"],
            license_name=LICENSE_NAME,
            license_url=LICENSE_URL,
            attribution=ATTRIBUTION,
            is_fixture=False,
            upstream_url=PROJECT_URL,
            source_sha256=self._meta["source_sha256"],
        )

    def get_entry(self, entry_id: str) -> DictionaryEntry | None:
        if not entry_id.startswith(ID_PREFIX) or not entry_id[len(ID_PREFIX) :].isdigit():
            return None
        with self._connect() as db:
            entries = self._load(db, [int(entry_id[len(ID_PREFIX) :])])
        if not entries:
            return None
        e = entries[0]
        return DictionaryEntry(
            entry_id=f"{ID_PREFIX}{e.id}",
            writings=tuple(k for k, _ in e.kanji),
            readings=tuple(r[0] for r in e.readings),
            senses=tuple(self._sense(i, s) for i, s in enumerate(e.senses, 1)),
        )

    def lookup(
        self,
        *,
        surface: str,
        lemma: str | None = None,
        reading: str | None = None,
        context: str | None = None,
    ) -> list[DictionaryCandidate]:
        """Entries written as the surface or lemma, or (for kana) read as it. ``reading`` (the
        tokenizer's reading, any kana) puts entries with that reading first; it never removes
        others."""
        surface, lemma = surface.strip(), (lemma or "").strip() or None
        want_reading = katakana_to_hiragana(reading) if reading else None
        probes: list[tuple[str, MatchType]] = [(surface, "surface")]
        if lemma and lemma != surface:
            probes.append((lemma, "lemma"))
        found: dict[int, tuple[MatchType, str]] = {}
        with self._connect() as db:
            for value, match_type in probes:
                for (entry_id,) in db.execute("SELECT DISTINCT entry_id FROM kanji WHERE text = ?", (value,)):
                    found.setdefault(entry_id, (match_type, value))
                for (entry_id,) in db.execute(
                    "SELECT DISTINCT entry_id FROM reading WHERE text = ?", (value,)
                ):
                    found.setdefault(entry_id, ("reading", value))
            entries = self._load(db, list(found))
        candidates = []
        for e in entries:
            kind, matched = found[e.id]
            writing, reading_ = self._pair(
                e,
                matched if kind != "reading" else None,
                matched if kind == "reading" else want_reading,
            )
            senses = self._applicable_senses(e, writing, reading_)
            candidates.append(
                (
                    (
                        # An inflected token (lemma differs) means the lemma's entry; then the
                        # written form; kana-only matches last.
                        {"lemma": 0, "surface": 1, "reading": 2}[kind],
                        0 if want_reading and katakana_to_hiragana(reading_) == want_reading else 1,
                        e.rank,
                        e.id,
                    ),
                    DictionaryCandidate(
                        entry_id=f"{ID_PREFIX}{e.id}",
                        writing=writing,
                        reading=reading_,
                        senses=senses,
                        match_type=kind,
                    ),
                )
            )
        return [c for _, c in sorted(candidates, key=lambda pair: pair[0])]

    def search(self, query: str, *, language: str, limit: int = 20) -> list[DictionaryCandidate]:
        """Japanese (kanji or kana, exact then prefix) or English (gloss words) search."""
        query = unicodedata.normalize("NFKC", query).strip()
        if not query:
            return []
        limit = max(1, min(limit, 50))
        with self._connect() as db:
            if language == "ja":
                # Exact matches, then prefix matches; within each, common and short words first.
                scored: dict[int, tuple[tuple[int, int, int], MatchType]] = {}
                for exact in (0, 1):
                    condition = "t.text LIKE ? ESCAPE '\\'" if exact else "t.text = ?"
                    pattern = _like_prefix(query) if exact else query
                    tables: tuple[tuple[str, MatchType], ...] = (("kanji", "surface"), ("reading", "reading"))
                    for table, kind in tables:
                        rows = db.execute(
                            f"SELECT t.entry_id, e.rank, length(min(t.text)) FROM {table} t "  # noqa: S608
                            f"JOIN entry e ON e.id = t.entry_id WHERE {condition} GROUP BY t.entry_id "
                            "ORDER BY e.rank, length(min(t.text)) LIMIT ?",
                            (pattern, limit),
                        )
                        for entry_id, rank, length in rows:
                            key = (exact, rank, length)
                            if entry_id not in scored or key < scored[entry_id][0]:
                                scored[entry_id] = (key, kind)
                hits: dict[int, MatchType] = {
                    i: kind for i, (_, kind) in sorted(scored.items(), key=lambda item: item[1][0])
                }
                ids = list(hits)[:limit]
                matched: dict[int, tuple[MatchType, str]] = {i: (hits[i], query) for i in ids}
            else:
                # bm25() cannot be used inside an aggregate: score in a materialized CTE first.
                rows = db.execute(
                    "WITH hits AS MATERIALIZED (SELECT entry_id, text, position, bm25(gloss_fts) AS score "
                    "FROM gloss_fts WHERE gloss_fts MATCH ?) "
                    "SELECT h.entry_id FROM hits h JOIN entry e ON e.id = h.entry_id GROUP BY h.entry_id "
                    # An exact gloss ("eat" or "to eat") in an early sense first, then commonness.
                    "ORDER BY min(CASE WHEN lower(h.text) IN (lower(?), 'to ' || lower(?)) "
                    "THEN h.position ELSE 100000 END), e.rank, min(h.score) LIMIT ?",
                    (_fts_query(query), query, query, limit),
                )
                ids = [entry_id for (entry_id,) in rows]
                matched = {i: ("english", "") for i in ids}
            entries = {e.id: e for e in self._load(db, ids)}
        out = []
        for entry_id in ids:
            e = entries[entry_id]
            kind, value = matched[entry_id]
            writing, reading = self._pair(
                e,
                value if kind == "surface" and any(k == value for k, _ in e.kanji) else None,
                value if kind == "reading" and any(r[0] == value for r in e.readings) else None,
            )
            out.append(
                DictionaryCandidate(
                    entry_id=f"{ID_PREFIX}{e.id}",
                    writing=writing,
                    reading=reading,
                    senses=self._applicable_senses(e, writing, reading),
                    match_type=kind,
                )
            )
        return out

    # -- helpers

    def _load(self, db: sqlite3.Connection, ids: list[int]) -> list[_Entry]:
        if not ids:
            return []
        marks = ",".join("?" * len(ids))
        entries = {
            i: _Entry(i, rank, [], [], [])
            for i, rank in db.execute(f"SELECT id, rank FROM entry WHERE id IN ({marks})", ids)  # noqa: S608
        }
        for i, text, common in db.execute(
            f"SELECT entry_id, text, common FROM kanji WHERE entry_id IN ({marks}) ORDER BY entry_id, ord",  # noqa: S608
            ids,
        ):
            entries[i].kanji.append((text, bool(common)))
        for i, text, common, no_kanji, restr in db.execute(
            f"SELECT entry_id, text, common, no_kanji, restr FROM reading WHERE entry_id IN ({marks}) "  # noqa: S608
            "ORDER BY entry_id, ord",
            ids,
        ):
            entries[i].readings.append((text, bool(common), bool(no_kanji), json.loads(restr)))
        glosses: dict[tuple[int, int], list[str]] = {}
        for i, sense_ord, text in db.execute(
            f"SELECT entry_id, sense_ord, text FROM gloss WHERE entry_id IN ({marks}) "  # noqa: S608
            "ORDER BY entry_id, sense_ord, ord",
            ids,
        ):
            glosses.setdefault((i, sense_ord), []).append(text)
        for i, ord_, pos, misc, field, dial, info, stagk, stagr in db.execute(
            f"SELECT entry_id, ord, pos, misc, field, dial, info, stagk, stagr FROM sense "  # noqa: S608
            f"WHERE entry_id IN ({marks}) ORDER BY entry_id, ord",
            ids,
        ):
            entries[i].senses.append(
                {
                    "glosses": glosses.get((i, ord_), []),
                    "pos": json.loads(pos),
                    "tags": json.loads(misc) + json.loads(field) + json.loads(dial),
                    "info": info,
                    "stagk": json.loads(stagk),
                    "stagr": json.loads(stagr),
                }
            )
        return [entries[i] for i in ids if i in entries]

    @staticmethod
    def _pair(e: _Entry, writing: str | None, reading: str | None) -> tuple[str | None, str]:
        """A writing and a reading that belong together (JMdict reading restrictions)."""

        def fits(r: tuple[str, bool, bool, list[str]], k: str | None) -> bool:
            return k is None or (not r[2] and (not r[3] or k in r[3]))

        if writing is None and e.kanji:
            # Kana match: the most usual writing this reading is used with, if any.
            if reading is not None:
                r = next(
                    (r for r in e.readings if katakana_to_hiragana(r[0]) == katakana_to_hiragana(reading)),
                    None,
                )
                if r is not None and r[2]:
                    return None, r[0]
                options = [k for k, _ in e.kanji if r is None or fits(r, k)]
                writing = options[0] if options else None
            else:
                writing = e.kanji[0][0]
        readings = [r for r in e.readings if fits(r, writing)] or e.readings
        chosen = next(
            (
                r[0]
                for r in readings
                if reading and katakana_to_hiragana(r[0]) == katakana_to_hiragana(reading)
            ),
            readings[0][0],
        )
        return writing, chosen

    def _applicable_senses(self, e: _Entry, writing: str | None, reading: str) -> tuple[DictionarySense, ...]:
        out = []
        for i, s in enumerate(e.senses, 1):
            if s["stagk"] and writing not in s["stagk"]:
                continue
            if s["stagr"] and reading not in s["stagr"]:
                continue
            out.append(self._sense(i, s))
        return tuple(out) or tuple(self._sense(i, s) for i, s in enumerate(e.senses, 1))

    def _sense(self, index: int, s: dict[str, Any]) -> DictionarySense:
        tags = [self._tags.get(t, t) for t in s["tags"]]
        if s["info"]:
            tags.append(s["info"])
        return DictionarySense(
            sense_index=index,
            glosses=tuple(s["glosses"]),
            part_of_speech=tuple(self._tags.get(p, p) for p in s["pos"]),
            usage_tags=tuple(tags),
        )


def _like_prefix(query: str) -> str:
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return escaped + "%"


def _fts_query(query: str) -> str:
    """Each word as a quoted FTS5 term (no FTS syntax from the user)."""
    words = re.findall(r"[\w'-]+", query.lower())
    return " ".join('"' + w.replace('"', "") + '"' for w in words) or '""'
