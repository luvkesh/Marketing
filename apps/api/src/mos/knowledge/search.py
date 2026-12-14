"""Brand-scoped hybrid search over knowledge chunks (backlog 1.5.4).

Keyword search uses Postgres full-text search with the ``simple`` configuration (no
stemming, so it works for Hindi and English alike). Semantic search uses cosine distance
on embeddings from the same model as the query. The two ranked lists are merged with
reciprocal rank fusion. Row-level security limits every query to the caller's
organization, and the brand filter limits it to one brand.
"""

from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.knowledge.embeddings import Embedder
from mos.knowledge.models import KnowledgeChunk as Chunk
from mos.knowledge.models import KnowledgeDocument as Doc

Mode = Literal["hybrid", "keyword", "semantic"]
RRF_K = 60
CANDIDATES = 50


@dataclass
class Hit:
    chunk_id: UUID
    document_id: UUID
    document_title: str
    trust: str
    ordinal: int
    page_start: int | None
    page_end: int | None
    text: str
    score: float = 0.0
    matched: list[str] = field(default_factory=list)
    similarity: float | None = None


def _hit(row: Any, similarity: float | None = None) -> Hit:
    return Hit(
        chunk_id=row[0],
        document_id=row[1],
        document_title=row[2],
        trust=row[3],
        ordinal=row[4],
        page_start=row[5],
        page_end=row[6],
        text=row[7],
        similarity=similarity,
    )


def _base() -> tuple[object, ...]:
    return (
        Chunk.id,
        Chunk.document_id,
        Doc.title,
        Doc.trust,
        Chunk.ordinal,
        Chunk.page_start,
        Chunk.page_end,
        Chunk.text,
    )


async def _keyword(session: AsyncSession, brand_id: UUID, q: str) -> list[Hit]:
    query = func.websearch_to_tsquery(literal_column("'simple'::regconfig"), q)
    rank = func.ts_rank_cd(Chunk.search_vector, query)
    rows = await session.execute(
        select(*_base(), rank.label("rank"))  # type: ignore[call-overload]
        .join(Doc, Doc.id == Chunk.document_id)
        .where(Chunk.brand_id == brand_id, Doc.status == "ready")
        .where(Chunk.search_vector.op("@@")(query))
        .order_by(rank.desc(), Chunk.id)
        .limit(CANDIDATES)
    )
    return [_hit(row) for row in rows]


async def _semantic(session: AsyncSession, brand_id: UUID, embedder: Embedder, q: str) -> list[Hit]:
    vector = await embedder.embed_query(q)
    distance = Chunk.embedding.cosine_distance(vector)
    rows = await session.execute(
        select(*_base(), distance.label("distance"))  # type: ignore[call-overload]
        .join(Doc, Doc.id == Chunk.document_id)
        .where(
            Chunk.brand_id == brand_id,
            Doc.status == "ready",
            Chunk.embedding_model == embedder.model,
        )
        .order_by(distance, Chunk.id)
        .limit(CANDIDATES)
    )
    hits = []
    for row in rows:
        similarity = 1.0 - float(row[8])
        if similarity >= embedder.min_similarity:
            hits.append(_hit(row, round(similarity, 4)))
    return hits


async def search(
    session: AsyncSession,
    brand_id: UUID,
    embedder: Embedder,
    q: str,
    *,
    mode: Mode = "hybrid",
    limit: int = 10,
) -> list[Hit]:
    lists: dict[str, list[Hit]] = {}
    if mode in ("hybrid", "keyword"):
        lists["keyword"] = await _keyword(session, brand_id, q)
    if mode in ("hybrid", "semantic"):
        lists["semantic"] = await _semantic(session, brand_id, embedder, q)
    fused: dict[UUID, Hit] = {}
    for name, hits in lists.items():
        for rank, hit in enumerate(hits, start=1):
            entry = fused.setdefault(hit.chunk_id, hit)
            entry.score += 1.0 / (RRF_K + rank)
            entry.matched.append(name)
            if hit.similarity is not None:
                entry.similarity = hit.similarity
    ranked = sorted(fused.values(), key=lambda h: (-h.score, str(h.chunk_id)))
    for hit in ranked:
        hit.score = round(hit.score, 6)
    return ranked[:limit]
