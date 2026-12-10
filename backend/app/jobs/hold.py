"""Which background jobs wait for replies.

A local model server answers one request at a time, so a reply sent while an analysis is being
written waits for it. When a background role shares the conversation model's server, its jobs
do not start while a reply is being prepared, and one already running is stopped and put back.
Roles on another server are never held.

Only kinds that write nothing before their final transaction, and that find their own finished
result when re-run, may be listed: they can be stopped at any point.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from app.core.settings import OPENAI_COMPATIBLE_PROVIDER, Settings
from app.jobs.queue import NO_HOLD, Hold
from app.services.scenes import KIND_GENERATE_OBJECTIVES
from app.services.session_summary import KIND_SUMMARIZE_SESSION
from app.services.session_title import KIND_TITLE_SESSION
from app.services.turns import KIND_ANALYZE_REPLY, KIND_CONVERSATION_REPLY, KIND_TRANSCRIBE

# Transcription counts: the reply to what is being transcribed comes next.
REPLY_KINDS = (KIND_TRANSCRIBE, KIND_CONVERSATION_REPLY)
ANALYSIS_KINDS = (KIND_ANALYZE_REPLY, KIND_SUMMARIZE_SESSION, KIND_TITLE_SESSION)
# manage_scene is not held: it is short, and the next reply should see the scene it updates.
SCENE_KINDS = (KIND_GENERATE_OBJECTIVES,)


def _server(url: str | None) -> tuple[str, int | None]:
    parts = urlsplit(url or "")
    host = parts.hostname or ""
    default = {"http": 80, "https": 443}.get(parts.scheme)
    return ("127.0.0.1" if host == "localhost" else host, parts.port or default)


def reply_hold(settings: Settings) -> Hold:
    """The hold to claim background jobs with, from which roles share the conversation server."""
    if settings.conversation_provider != OPENAI_COMPATIBLE_PROVIDER or not settings.worker_reply_hold_seconds:
        return NO_HOLD
    server = _server(settings.conversation_base_url)
    kinds: tuple[str, ...] = ()
    if (
        settings.analysis_provider == OPENAI_COMPATIBLE_PROVIDER
        and _server(settings.analysis_base_url) == server
    ):
        kinds += ANALYSIS_KINDS
    if (
        settings.scene_manager_provider == OPENAI_COMPATIBLE_PROVIDER
        and _server(settings.scene_manager_base_url) == server
    ):
        kinds += SCENE_KINDS
    return Hold(kinds=kinds, while_kinds=REPLY_KINDS, max_seconds=settings.worker_reply_hold_seconds)
