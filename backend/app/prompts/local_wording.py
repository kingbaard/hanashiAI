"""Wording for the off-by-default ``ADULT_CONTENT`` setting (ADR 021, 047), kept out of the
repository.

It is read from a local JSON file that git ignores: ``ADULT_CONTENT_FILE``, else
``app/prompts/adult_content.local.json``. Keys: ``close_friend`` (added to the close-friend
style's instructions) and ``touch`` (the partner's actions; replaces ``TOUCH``). A missing file or
key means the setting acts as off for that part, whatever ``ADULT_CONTENT`` says. The age rule
(``domain/ages.py``) applies before either is used.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

DEFAULT_FILE = Path(__file__).with_name("adult_content.local.json")
KEYS = ("close_friend", "touch")


@lru_cache(maxsize=1)
def local_wording() -> dict[str, str]:
    path = Path(os.environ.get("ADULT_CONTENT_FILE") or DEFAULT_FILE)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v.strip() for k in KEYS if isinstance(v := data.get(k), str) and v.strip()}
