"""Provisional embedding client (backlog 1.5.3). The full model gateway arrives in P2 and
takes over provider routing, budgets and cost metering.

``BedrockCohereEmbedder`` calls Cohere Embed Multilingual v3 on Amazon Bedrock, which is
available in-region in ap-south-1 (Mumbai) and covers Hindi and English. API reference,
read 2026-12-13:
- https://docs.aws.amazon.com/bedrock/latest/userguide/model-parameters-embed-v3.html
  (``texts`` up to 96 per call, about 2,048 characters each; ``input_type``
  ``search_document`` or ``search_query``; ``truncate``; response ``embeddings`` is a
  list of 1,024-float vectors in input order)
- https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-cohere-embed-multilingual.html

``LocalHashingEmbedder`` is for local development and CI only. It hashes words into a
vector, so it finds shared words, not meaning. Its model name says so, every chunk records
which model embedded it, and settings refuse it in staging and production.
"""

import asyncio
import hashlib
import itertools
import json
import math
import re
from typing import TYPE_CHECKING, Any, Protocol

import boto3
from botocore.exceptions import BotoCoreError, ClientError

if TYPE_CHECKING:
    from mypy_boto3_bedrock_runtime import BedrockRuntimeClient

DIMENSIONS = 1024
COHERE_BATCH = 96
COHERE_MAX_CHARS = 2048


class EmbeddingError(Exception):
    """The provider could not embed. Callers fail the step; they never store zeros."""


class Embedder(Protocol):
    model: str
    min_similarity: float

    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


class BedrockCohereEmbedder:
    min_similarity = 0.2

    def __init__(
        self, client: "BedrockRuntimeClient", model_id: str = "cohere.embed-multilingual-v3"
    ) -> None:
        self._client = client
        self._model_id = model_id
        self.model = f"bedrock:{model_id}"

    @classmethod
    def for_region(cls, region: str, model_id: str) -> "BedrockCohereEmbedder":
        return cls(boto3.client("bedrock-runtime", region_name=region), model_id)

    def _invoke(self, texts: list[str], input_type: str) -> list[list[float]]:
        body = {
            "texts": [t[:COHERE_MAX_CHARS] for t in texts],
            "input_type": input_type,
            "truncate": "END",
        }
        try:
            resp = self._client.invoke_model(
                modelId=self._model_id,
                body=json.dumps(body),
                contentType="application/json",
                accept="application/json",
            )
            payload: dict[str, Any] = json.loads(resp["body"].read())
        except (ClientError, BotoCoreError) as exc:
            raise EmbeddingError(f"bedrock: {exc.__class__.__name__}") from exc
        vectors = payload.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise EmbeddingError("bedrock: unexpected response shape")
        if any(len(v) != DIMENSIONS for v in vectors):
            raise EmbeddingError("bedrock: unexpected embedding size")
        return [[float(x) for x in v] for v in vectors]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for start in range(0, len(texts), COHERE_BATCH):
            batch = texts[start : start + COHERE_BATCH]
            out.extend(await asyncio.to_thread(self._invoke, batch, "search_document"))
        return out

    async def embed_query(self, text: str) -> list[float]:
        return (await asyncio.to_thread(self._invoke, [text], "search_query"))[0]


_WORD = re.compile(r"\w+", re.UNICODE)


class LocalHashingEmbedder:
    """Signed feature hashing of words and word pairs. Lexical only; local/CI only."""

    model = "local:hashing-v1"
    min_similarity = 0.05

    def _vector(self, text: str) -> list[float]:
        words = [w.casefold() for w in _WORD.findall(text)]
        features = words + [f"{a} {b}" for a, b in itertools.pairwise(words)]
        vec = [0.0] * DIMENSIONS
        for feature in features:
            digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % DIMENSIONS
            vec[index] += 1.0 if digest[4] & 1 else -1.0
        norm = math.sqrt(sum(x * x for x in vec))
        return [x / norm for x in vec] if norm else vec

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


def embedder_from_settings(provider: str, region: str, model_id: str) -> Embedder:
    if provider == "bedrock_cohere":
        return BedrockCohereEmbedder.for_region(region, model_id)
    return LocalHashingEmbedder()
