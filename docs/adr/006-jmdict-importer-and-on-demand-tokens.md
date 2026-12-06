# ADR 006 — Own JMdict importer; tokens computed on demand

**Status:** Accepted (M5) · **Date:** 2026-12-05 · **Amends:** TDD §4.1 (`token_annotations`), §7 ("Wrap Jamdict"); README stack table

## Context

M5 needs a local, versioned JMdict (FR-070–076) and Sudachi tokenization with revision-safe
offsets (FR-073, FR-075). The TDD names Jamdict ("or equivalent versioned importer", FR-072) and
a stored `token_annotations` table.

## Decision

1. **Dictionary: our own importer, not Jamdict.** `backend/scripts/import_jmdict.py` turns the
   official EDRDG `JMdict_e.gz` into a read-only SQLite file (schema in
   `app/providers/jmdict.py`: entries, writings, readings with restrictions, senses with
   POS/misc/field/dialect codes and their descriptions, glosses, an FTS5 index on glosses). It
   records the release date (`JMdict created:`) and the source file's SHA-256, writes to a
   temporary file, smoke-tests it and only then replaces the served file. `JMDICT_VERSION`
   pins the release: the API refuses to start with a different one.
   *Why:* a current JMdict release, a pinned checksum and full control of what is kept
   (reading restrictions, sense restrictions), with no extra runtime dependency.
   I believe the `jamdict-data` package ships an older JMdict release, but did not check its
   current version before choosing.
2. **Lookup semantics.** Candidates are entries written as the token's surface or lemma, or read
   as it (kana). Ranking only orders: lemma match of an inflected token, then written form, then
   reading; JMdict "common" priority and frequency band break ties. Nothing is dropped and no
   context-based choice is made (AT-04); the API marks results with several candidates
   `ambiguous`. Senses keep JMdict order; `stagk`/`stagr` restrictions decide which senses apply
   to the shown writing/reading.
3. **Tokenizer:** SudachiPy + `sudachidict_core` (Apache-2.0), split mode C. A clickable *word*
   is a content morpheme plus following auxiliary verbs (食べ+まし+た → 食べました, looked up as
   食べる); long compounds also carry their mode-A parts for lookup when the compound has no
   entry. Furigana is aligned to kanji runs; with no usable reading, none is shown.
4. **Tokens are computed per request, not stored.** `GET /turns/{id}/tokens?revision_no=` tokenizes
   exactly the requested revision (about a millisecond), so annotations cannot point into an
   outdated transcript and there is nothing to invalidate after an edit. The browser shows them
   only if their `text` equals the displayed text. The `token_annotations` table is not created;
   revisit if vocabulary views (M7/M8) need stored tokens.

## Consequences

- The dictionary file (~95 MB for JMdict 2026-12-06, 219,410 entries) is built outside the
  container and mounted read-only at `/data/dictionary` (DEPLOYMENT.md). CI uses a small
  hand-written fixture in JMdict format (`tests/data/jmdict_sample.xml`); one test runs against
  the real file when present.
- **Licence:** JMdict is CC BY-SA 4.0 under the EDRDG licence; attribution, release, licence
  link and checksum are shown on `/sources` (FR-076). Check the EDRDG terms again before any
  commercial release (TDD §7).
- English search ranks exact glosses in early senses first, then commonness; it is a
  convenience, not a frequency claim. Search ranking has been tried by hand on a few words
  (eat, movie, bridge, apartment, たべ, はし), not evaluated.
