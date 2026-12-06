"""Dictionary (M5): local JMdict lookups, search and attribution. No LLM, no network (FR-070, AT-10)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, Request
from fastapi.concurrency import run_in_threadpool

from app.api.errors import error_responses
from app.providers.jmdict import has_japanese
from app.providers.protocols import DictionaryProvider
from app.providers.types import DictionaryProvenance
from app.schemas.dictionary import DictionaryEntryOut, DictionaryLookup, DictionarySearch
from app.services.errors import NotFound

router = APIRouter(prefix="/dictionary", tags=["dictionary"])

Text = Annotated[str, Query(min_length=1, max_length=100)]
OptionalText = Annotated[str | None, Query(min_length=1, max_length=100)]


class EntryNotFound(NotFound):
    code = "entry_not_found"


def _provider(request: Request) -> DictionaryProvider:
    provider: DictionaryProvider = request.app.state.providers.dictionary
    return provider


@router.get("/lookup", response_model=DictionaryLookup, operation_id="lookupWord")
async def lookup(
    request: Request, surface: Text, lemma: OptionalText = None, reading: OptionalText = None
) -> DictionaryLookup:
    """Entries for a word as written (``surface``), its dictionary form (``lemma``, e.g. 食べる
    for 食べました) or, for kana, its reading. ``reading`` (from the tokenizer) only reorders."""
    provider = _provider(request)
    candidates = await run_in_threadpool(provider.lookup, surface=surface, lemma=lemma, reading=reading)
    return DictionaryLookup(
        surface=surface,
        lemma=lemma,
        reading=reading,
        candidates=candidates,
        ambiguous=len(candidates) > 1,
        provenance=provider.get_version(),
    )


@router.get("/search", response_model=DictionarySearch, operation_id="searchDictionary")
async def search(
    request: Request,
    q: Text,
    language: Literal["ja", "en"] | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> DictionarySearch:
    """Search by Japanese (kanji or kana; exact, then prefix) or English (gloss words) (FR-052).
    Without ``language``, a query containing Japanese characters is Japanese."""
    lang: Literal["ja", "en"] = language or ("ja" if has_japanese(q) else "en")
    provider = _provider(request)
    candidates = await run_in_threadpool(provider.search, q, language=lang, limit=limit)
    return DictionarySearch(query=q, language=lang, candidates=candidates, provenance=provider.get_version())


@router.get(
    "/entries/{entry_id}",
    response_model=DictionaryEntryOut,
    operation_id="getDictionaryEntry",
    responses=error_responses(404),
)
async def get_entry(request: Request, entry_id: Annotated[str, Path(max_length=40)]) -> DictionaryEntryOut:
    """A whole entry: every writing, reading and sense in JMdict order."""
    provider = _provider(request)
    entry = await run_in_threadpool(provider.get_entry, entry_id)
    if entry is None:
        raise EntryNotFound("no such dictionary entry")
    return DictionaryEntryOut(entry=entry, provenance=provider.get_version())


@router.get("/version", response_model=DictionaryProvenance, operation_id="getDictionaryVersion")
async def get_version(request: Request) -> DictionaryProvenance:
    """Dataset, release and licence: shown on the Sources page (FR-076, AT-11)."""
    return _provider(request).get_version()
