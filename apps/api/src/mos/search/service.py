"""Finds a brand's products, markets, competitors, audiences, objectives, approved claims,
knowledge documents and confirmed facts by name, for the ⌘K command palette."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import ColumnElement, String, case, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from mos.audience.models import AudienceSegment
from mos.brand.models import ApprovedClaim
from mos.catalog.models import Competitor, Market, Product
from mos.knowledge.models import KnowledgeDocument, VerifiedBusinessFact
from mos.objectives.models import BusinessObjective

Kind = Literal[
    "product", "market", "competitor", "audience", "objective", "claim", "document", "fact"
]
# Display order among results that match equally well.
KINDS: tuple[Kind, ...] = (
    "product",
    "objective",
    "document",
    "audience",
    "claim",
    "fact",
    "competitor",
    "market",
)
# Kinds that need ``knowledge.read``; the rest need ``company.read``.
KNOWLEDGE_KINDS: frozenset[Kind] = frozenset({"document", "fact"})
MIN_QUERY, MAX_QUERY = 2, 100
TITLE_MAX = 120
Column = ColumnElement[Any] | InstrumentedAttribute[Any]


@dataclass(frozen=True)
class Hit:
    kind: Kind
    id: UUID
    title: str
    detail: str | None
    status: str | None
    # 0 the whole name, 1 the start of the name, 2 a word in it, 3 anywhere else.
    rank: int


def _literal(query: str) -> str:
    """``query`` for ILIKE with its own %, _ and backslash taken literally."""
    return query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def contains(query: str) -> str:
    return f"%{_literal(query)}%"


def starts_with(query: str) -> str:
    return f"{_literal(query)}%"


def rank(text: str, query: str) -> int:
    t, q = text.casefold(), query.casefold()
    if t == q:
        return 0
    if t.startswith(q):
        return 1
    if any(word.startswith(q) for word in t.replace("-", " ").split()):
        return 2
    return 3


def shorten(text: str, limit: int = TITLE_MAX) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _match(columns: Sequence[Column], pattern: str) -> ColumnElement[bool]:
    return or_(*(c.ilike(pattern, escape="\\") for c in columns))


def _closest_first(column: Column, query: str) -> ColumnElement[int]:
    """Whole-name matches, then prefixes, then the rest (so the limit keeps the best)."""
    return case(
        (func.lower(column) == query.casefold(), 0),
        (column.ilike(starts_with(query), escape="\\"), 1),
        else_=2,
    )


async def search(
    session: AsyncSession,
    brand_id: UUID,
    query: str,
    kinds: frozenset[Kind],
    limit: int,
) -> list[Hit]:
    """At most ``limit`` records of ``kinds`` whose name contains ``query``, best first."""
    pattern = contains(query)
    hits: list[Hit] = []

    async def rows(
        entity: Any,
        title: Column,
        match: Sequence[Column],
        *extra: Column,
    ) -> Sequence[Any]:
        stmt = (
            select(entity.id, title, *extra)
            .where(entity.brand_id == brand_id, _match(match, pattern))
            .order_by(_closest_first(title, query), func.length(title), title)
            .limit(limit)
        )
        return (await session.execute(stmt)).all()

    if "product" in kinds:
        for id_, name, sku, status in await rows(
            Product, Product.name, [Product.name, Product.sku], Product.sku, Product.status
        ):
            hits.append(
                Hit(
                    "product",
                    id_,
                    name,
                    f"SKU {sku}",
                    status,
                    min(rank(name, query), rank(sku, query)),
                )
            )
    if "objective" in kinds:
        for id_, name, status in await rows(
            BusinessObjective,
            BusinessObjective.name,
            [BusinessObjective.name],
            BusinessObjective.status,
        ):
            hits.append(Hit("objective", id_, name, None, status, rank(name, query)))
    if "document" in kinds:
        for id_, title, filename, status in await rows(
            KnowledgeDocument,
            KnowledgeDocument.title,
            [KnowledgeDocument.title, KnowledgeDocument.filename],
            KnowledgeDocument.filename,
            KnowledgeDocument.status,
        ):
            best = min(rank(title, query), rank(filename, query))
            hits.append(Hit("document", id_, title, filename, status, best))
    if "audience" in kinds:
        for id_, name, status in await rows(
            AudienceSegment, AudienceSegment.name, [AudienceSegment.name], AudienceSegment.status
        ):
            hits.append(Hit("audience", id_, name, None, status, rank(name, query)))
    if "claim" in kinds:
        for id_, text, status in await rows(
            ApprovedClaim,
            ApprovedClaim.claim_text,
            [ApprovedClaim.claim_text],
            ApprovedClaim.status,
        ):
            hits.append(Hit("claim", id_, shorten(text), None, status, rank(text, query)))
    if "fact" in kinds:
        value = cast(VerifiedBusinessFact.value, String)
        fact_stmt = (
            select(VerifiedBusinessFact.id, VerifiedBusinessFact.key, value)
            .where(
                VerifiedBusinessFact.brand_id == brand_id,
                VerifiedBusinessFact.is_current.is_(True),
                VerifiedBusinessFact.status == "confirmed",
                _match([VerifiedBusinessFact.key, value], pattern),
            )
            .order_by(_closest_first(VerifiedBusinessFact.key, query), VerifiedBusinessFact.key)
            .limit(limit)
        )
        for id_, key, text in (await session.execute(fact_stmt)).all():
            best = min(rank(key, query), rank(text, query))
            hits.append(Hit("fact", id_, key, shorten(text, 80), "confirmed", best))
    if "competitor" in kinds:
        for id_, name in await rows(Competitor, Competitor.name, [Competitor.name]):
            hits.append(Hit("competitor", id_, name, None, None, rank(name, query)))
    if "market" in kinds:
        place = func.concat_ws(", ", func.nullif(Market.region, ""), Market.country)
        market_stmt = (
            select(Market.id, place, Market.currency, Market.status)
            .where(Market.brand_id == brand_id, _match([Market.country, Market.region], pattern))
            .order_by(place)
            .limit(limit)
        )
        for id_, name, currency, status in (await session.execute(market_stmt)).all():
            hits.append(Hit("market", id_, name, currency, status, rank(name, query)))

    order = {k: i for i, k in enumerate(KINDS)}
    hits.sort(key=lambda h: (h.rank, order[h.kind], h.title.casefold()))
    return hits[:limit]
