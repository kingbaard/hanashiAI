"""Import JMdict (EDRDG) into the read-only SQLite file the API serves (M5, ADR 006).

Download the English JMdict yourself (no network access here), then import it:

    curl -L -o JMdict_e.gz http://ftp.edrdg.org/pub/Nihongo/JMdict_e.gz
    uv run python scripts/import_jmdict.py JMdict_e.gz ../.data/dictionary/jmdict.sqlite \\
        [--expect-sha256 <hash>]

Prints the release date, the source file's SHA-256 and the built content's SHA-256 to pin
(``JMDICT_VERSION``, ``JMDICT_CONTENT_SHA256`` and the deployment notes).
The import writes a temporary file and replaces the target only when it is complete, so the
previous dictionary stays usable until then (TDD §7: offline import, smoke test, switch).
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.providers.jmdict import JmdictDictionaryProvider, import_jmdict

SMOKE = [("食べる", "to eat"), ("映画", "movie"), ("はし", "chopsticks")]


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("source", type=Path, help="JMdict_e.gz (or uncompressed XML)")
    parser.add_argument("target", type=Path, help="SQLite file to create or replace")
    parser.add_argument("--expect-sha256", help="refuse a source file with a different checksum")
    args = parser.parse_args()

    if args.expect_sha256:
        actual = hashlib.sha256(args.source.read_bytes()).hexdigest()
        if actual != args.expect_sha256.lower():
            sys.exit(f"checksum mismatch: {actual} != {args.expect_sha256}")
    staged = args.target.with_name(args.target.name + ".new")
    result = import_jmdict(args.source, staged)
    # Smoke test the new file before it replaces the served one.
    provider = JmdictDictionaryProvider(staged)
    for word, gloss in SMOKE:
        found = [g for c in provider.lookup(surface=word) for s in c.senses for g in s.glosses]
        if gloss not in found:
            staged.unlink()
            sys.exit(f"smoke test failed: {word} -> {found[:8]} (expected the gloss {gloss!r})")
    staged.replace(args.target)
    print(f"JMdict {result.dataset_version}: {result.entries} entries -> {args.target}")
    print(f"source sha256: {result.source_sha256}")
    print(f"content sha256: {result.content_sha256} (JMDICT_CONTENT_SHA256 pins it)")


if __name__ == "__main__":
    main()
