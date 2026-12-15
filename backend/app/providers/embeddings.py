"""Text embeddings for the partner's memory (ADR 041).

``OpenAICompatibleEmbeddingModel`` calls ``POST /v1/embeddings``: llama-server started with
``--embeddings``, Ollama, or a hosted provider. The model is configuration (``EMBEDDING_MODEL``);
the default is intfloat/multilingual-e5-small, which expects ``query: `` and ``passage: ``
prefixes (``EMBEDDING_QUERY_PREFIX`` / ``EMBEDDING_PASSAGE_PREFIX``).

``FakeEmbeddingModel`` is deterministic, for tests: hashed character bigrams, so texts that share
words are similar. It is not a language model and its scores mean nothing beyond tests.
"""

from __future__ import annotations

import hashlib
import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import httpx

from app.providers.breaker import Breaker
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.http import json_body, make_client, send

Purpose = Literal["query", "passage"]
PROVIDER = "openai_compatible"
FAKE_PROVIDER = "fake"
MAX_BATCH = 32


@dataclass(frozen=True)
class Embeddings:
    vectors: tuple[tuple[float, ...], ...]  # unit length, one per text, in order
    model_id: str


def normalize(vector: Sequence[float]) -> tuple[float, ...]:
    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0 or not math.isfinite(norm):
        raise ValueError("zero or non-finite vector")
    return tuple(x / norm for x in vector)


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Of unit vectors: their dot product."""
    return sum(x * y for x, y in zip(a, b, strict=True))


class OpenAICompatibleEmbeddingModel:
    role = "embedding"

    def __init__(
        self,
        *,
        base_url: str,
        model_id: str,
        api_key: str | None,
        timeout_seconds: float,
        query_prefix: str = "",
        passage_prefix: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
        breaker: Breaker | None = None,
    ) -> None:
        self.model_id = model_id
        self._prefix: dict[Purpose, str] = {"query": query_prefix, "passage": passage_prefix}
        self._client = make_client(
            base_url, timeout_seconds=timeout_seconds, api_key=api_key, transport=transport, breaker=breaker
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def embed(self, texts: Sequence[str], *, purpose: Purpose) -> Embeddings:
        if not texts:
            return Embeddings(vectors=(), model_id=self.model_id)
        if len(texts) > MAX_BATCH:
            raise self._error(ProviderErrorCode.CONFIGURATION_ERROR, f"at most {MAX_BATCH} texts at once")
        body = {"model": self.model_id, "input": [self._prefix[purpose] + t for t in texts]}
        response = await send(self._client.post("embeddings", json=body), role=self.role, provider=PROVIDER)
        data = json_body(response, role=self.role, provider=PROVIDER)
        try:
            rows = sorted(data["data"], key=lambda d: int(d["index"]))
            vectors = tuple(normalize([float(x) for x in d["embedding"]]) for d in rows)
        except (KeyError, TypeError, ValueError):
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "unexpected embeddings response") from None
        if len(vectors) != len(texts) or len({len(v) for v in vectors}) != 1:
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "wrong number or size of vectors")
        return Embeddings(vectors=vectors, model_id=str(data.get("model") or self.model_id))

    def _error(self, code: ProviderErrorCode, message: str) -> ProviderError:
        return ProviderError(code, role=self.role, provider=PROVIDER, message=message)


class FakeEmbeddingModel:
    """Deterministic test double (see the module docstring). ``fail`` makes every call raise."""

    role = "embedding"
    DIMS = 512

    def __init__(self, model_id: str = "fake-embedding") -> None:
        self.model_id = model_id
        self.calls: list[tuple[Purpose, tuple[str, ...]]] = []
        self.fail: ProviderErrorCode | None = None

    async def aclose(self) -> None:
        return None

    async def embed(self, texts: Sequence[str], *, purpose: Purpose) -> Embeddings:
        self.calls.append((purpose, tuple(texts)))
        if self.fail is not None:
            raise ProviderError(self.fail, role=self.role, provider=FAKE_PROVIDER, message="injected")
        return Embeddings(vectors=tuple(self._vector(t) for t in texts), model_id=self.model_id)

    def _vector(self, text: str) -> tuple[float, ...]:
        v = [0.0] * self.DIMS
        chars = [c for c in text if not c.isascii() and c not in "。、！？「」"]
        for a, b in itertools.pairwise(chars):
            v[int(hashlib.sha256((a + b).encode()).hexdigest(), 16) % self.DIMS] += 1.0
        if not any(v):
            v[0] = 1.0
        return normalize(v)
