# ADR 051: Check the built dictionary against its content hash at startup

**Status:** Accepted · **Date:** 2026-12-16 · **Amends:** ADR 006 (JMdict import and provider).
**Migration:** none (a new `meta` key in the dictionary file). **API:** none.
**Setting:** `JMDICT_CONTENT_SHA256` (optional pin).

## Context

The importer recorded the SHA-256 of the downloaded `JMdict_e.gz`, and `JMDICT_VERSION` pinned the
release date, but nothing checked the SQLite file the app actually serves. A file changed after
import, by hand, by a broken copy or by someone with access to the volume, would be served as
JMdict, and the analyzer would cite it (PA3 failure injection 2 poisoned the senses of マンション
and ナイーブ in code; ADR 050 stops a contradicting sense being shown as support, but not a changed
file being served).

The file's own bytes are not a usable hash: SQLite page layout, `VACUUM` and the `imported_at`
time differ between two imports of the same release.

## Decision

- The importer hashes what the provider serves: every row of `tag`, `entry`, `kanji`, `reading`,
  `sense` and `gloss`, table by table in primary-key order, each row as compact JSON
  (`app.providers.jmdict.content_sha256`). It stores the result as `meta.content_sha256` and
  prints it. `meta` (which holds the hash) and `gloss_fts` (an index rebuilt from `gloss`) are
  not hashed.
- When the provider opens the file (API and worker startup), it recomputes the hash and refuses a
  file whose content does not match the recorded hash. `build_providers` turns that into a
  `configuration_error`, so the process does not start.
- `JMDICT_CONTENT_SHA256`, if set, must also match. The self-check alone does not stop someone who
  changes a gloss and rewrites the recorded hash; a pin kept in configuration does.
- A file imported before this ADR has no recorded hash: it opens with a warning in the log (and the
  hash it has now), unless a pin is set, which is then checked.

## Consequences

- About 2.1 s more at each API and worker start with the full JMdict (1.42 million rows, measured
  once on the development machine). Lookups are unchanged.
- Two imports of the same release give the same hash, so a pin made on one machine holds for
  another. A new JMdict release changes it: update the pin with `JMDICT_VERSION`.
- The grader stack downloads the current JMdict when its volume is empty, so it cannot be pinned
  in advance; it still gets the self-check.
- It checks the file only. A change in code, as in the PA3 injection's wrapper, is not caught here;
  ADR 050's citation check is the control for that.
- The development dictionary in `.data/` predates this ADR: re-import it to get the check.
