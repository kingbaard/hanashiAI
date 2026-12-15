"""Download the model files for the grader stack (ADR 042), each checked against a pinned SHA-256.

Runs once in the ``models`` container and writes to the ``models`` volume:
- Gemma 4 12B (Q4_K_M) and its speculative-decoding draft model, the exact blobs behind
  ``ollama pull gemma4:12b`` that the app was evaluated with, fetched by digest from the public
  Ollama registry (so a later change to the ``gemma4:12b`` tag cannot change them);
- the three LoRA adapters (beginner level, Kansai, Tsugaru), from this repository's GitHub release.

A file already present and verified is skipped (a ``.sha256`` marker records the check), and an
interrupted download resumes. Standard library only.

    python fetch_models.py /models
"""

from __future__ import annotations

import hashlib
import os
import sys
import time
import urllib.request
from pathlib import Path

OLLAMA = "https://registry.ollama.ai/v2/library/gemma4/blobs/sha256:"
RELEASE = os.environ.get(
    "ADAPTERS_BASE_URL",
    "https://github.com/kingbaard/hanashiAI/releases/download/adapters-v1",
)

# (file name, URL, SHA-256, size in bytes)
FILES = [
    (
        "gemma4-12b-q4_k_m.gguf",
        OLLAMA + "bb722270d54346adc198f213851dbe0207e87c3ecf2a0aff4d92262726215391",
        "bb722270d54346adc198f213851dbe0207e87c3ecf2a0aff4d92262726215391",
        7381383680,
    ),
    (
        "gemma4-12b-draft.gguf",
        OLLAMA + "7008a656050bed18f6741406a631e83fa75ee1a02308f2e4f40d978cfbb3ce4b",
        "7008a656050bed18f6741406a631e83fa75ee1a02308f2e4f40d978cfbb3ce4b",
        465109152,
    ),
    (
        "level-beginner-v3.gguf",
        f"{RELEASE}/level-beginner-v3.gguf",
        "6903a2faa08e7b2568b8c9f34cc07bc5b2c6ed8ee0012747a2dfaadf46481d10",
        131182912,
    ),
    (
        "style-kansai-v1.gguf",
        f"{RELEASE}/style-kansai-v1.gguf",
        "c4e4af94088c7839f356e0194a8d1fd986eafe060aa7db2e89172f222aa27dd8",
        131182912,
    ),
    (
        "style-tsugaru-v1.gguf",
        f"{RELEASE}/style-tsugaru-v1.gguf",
        "909fa616fc6a3dba48d600f6d4ba126ef2c45d60f3a3077a68bafef068ff9b17",
        131182592,
    ),
]

CHUNK = 1 << 20


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(CHUNK * 8):
            digest.update(block)
    return digest.hexdigest()


def verified(path: Path, expected: str, size: int) -> bool:
    marker = path.with_name(path.name + ".sha256")
    if not path.exists() or path.stat().st_size != size:
        return False
    if marker.exists() and marker.read_text().strip() == expected:
        return True
    print(f"  checking {path.name}…", flush=True)
    if sha256(path) != expected:
        return False
    marker.write_text(expected + "\n")
    return True


def download(url: str, target: Path, size: int) -> None:
    part = target.with_name(target.name + ".part")
    for attempt in range(1, 6):
        have = part.stat().st_size if part.exists() else 0
        if have > size:
            part.unlink()
            have = 0
        request = urllib.request.Request(
            url, headers={"User-Agent": "hanashi-grader-fetch"}
        )
        if have:
            request.add_header("Range", f"bytes={have}-")
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                if (
                    have and response.status != 206
                ):  # the server ignored the range: start over
                    have = 0
                mode = "ab" if have else "wb"
                done, shown, started = have, -1, time.monotonic()
                with part.open(mode) as out:
                    while block := response.read(CHUNK):
                        out.write(block)
                        done += len(block)
                        percent = done * 100 // size
                        if percent // 5 != shown // 5:
                            shown = percent
                            rate = (
                                (done - have)
                                / max(time.monotonic() - started, 1e-3)
                                / 1e6
                            )
                            print(
                                f"  {target.name}: {percent}% ({rate:.0f} MB/s)",
                                flush=True,
                            )
            if part.stat().st_size == size:
                part.replace(target)
                return
            print(f"  {target.name}: short download, resuming", flush=True)
        # Network and HTTP errors alike: urllib's HTTPError is an OSError.
        except OSError as exc:
            print(
                f"  {target.name}: attempt {attempt} failed ({exc}); retrying",
                flush=True,
            )
            time.sleep(min(30, 2**attempt))
    sys.exit(f"could not download {url}")


def main() -> None:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "/models")
    root.mkdir(parents=True, exist_ok=True)
    total = sum(size for *_, size in FILES)
    print(f"Model files: {len(FILES)} ({total / 1e9:.1f} GB) in {root}", flush=True)
    for name, url, expected, size in FILES:
        target = root / name
        if verified(target, expected, size):
            print(f"  {name}: present", flush=True)
            continue
        for attempt in (1, 2):
            print(f"  {name}: downloading {size / 1e6:.0f} MB", flush=True)
            download(url, target, size)
            if verified(target, expected, size):
                break
            # A bad partial file from an earlier run, or a corrupted transfer: start afresh once.
            target.unlink(missing_ok=True)
            target.with_name(name + ".part").unlink(missing_ok=True)
            if attempt == 2:
                sys.exit(f"{name}: checksum mismatch twice; is the URL right? {url}")
            print(
                f"  {name}: checksum mismatch; downloading again from the start",
                flush=True,
            )
    print("Model files ready.", flush=True)


if __name__ == "__main__":
    main()
