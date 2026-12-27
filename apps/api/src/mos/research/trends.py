"""Trend signals: the brand's rising and emerging topics, from its own numbers (backlog
6.9.1). Detection computes them in code (``mos.measurement.search_trends``) and keeps each
once per source, term and window; it runs after each Search Console query sync and when a
person asks. A signal can be dismissed with a reason, or cited as research and made into an
opportunity (``mos.opportunities.trends``). Nothing here calls a model.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.timezones import known_zone
from mos.measurement import search_trends
from mos.measurement.models import DataSource
from mos.measurement.search_trends import Comparison
from mos.research.models import ResearchSource, TrendSignal
from mos.research.service import record_source
from mos.tenancy.models import Brand

DETECTED = "research.trends_detected"
MAX_LIST = 200


@dataclass(frozen=True)
class Detection:
    comparison: Comparison
    created: list[TrendSignal]
    # Signals of this window that were already kept.
    unchanged: int


def percent(growth: Decimal) -> str:
    """Growth 1.25 → "125"; whole percent, half to even (display only)."""
    return str((growth * 100).quantize(Decimal(1)))


def _day(d: date) -> str:
    """8 October 2026 → "8 Oct 2026", as the app writes days."""
    return f"{d.day} {d:%b %Y}"


def sentence(signal: TrendSignal) -> str:
    """What the signal rests on, in words, from its stored numbers."""
    current = f"{_day(signal.current_start)} to {_day(signal.current_end)}"
    previous = f"{_day(signal.previous_start)} to {_day(signal.previous_end)}"
    clicks = signal.detail.get("current", {}).get("clicks")
    clicked = f" and {clicks} clicks" if clicks is not None else ""
    if signal.kind == "rising":
        assert signal.growth is not None  # noqa: S101 (rising_has_growth)
        return (
            f"Search Console impressions for “{signal.term}” rose {percent(signal.growth)}% "
            f"week over week: {signal.previous_value} from {previous}, "
            f"{signal.current_value} from {current}{clicked}."
        )
    return (
        f"Search Console listed “{signal.term}” on each day from {current} "
        f"({signal.current_value} impressions{clicked}) and on none of the 7 days before. "
        "Not listed is not zero (Search Console lists a day's top 1,000 queries by clicks), "
        "so how much it grew is unavailable."
    )


def content_hash(signal: TrendSignal) -> str:
    content = {
        "source": signal.source,
        "data_source_id": str(signal.data_source_id),
        "term": signal.term,
        "kind": signal.kind,
        "measure": signal.measure,
        "windows": [
            d.isoformat()
            for d in (
                signal.previous_start,
                signal.previous_end,
                signal.current_start,
                signal.current_end,
            )
        ],
        "current": [signal.current_value, signal.current_days],
        "previous": [signal.previous_value, signal.previous_days],
        "growth": None if signal.growth is None else str(signal.growth),
        "growth_reason": signal.growth_reason,
        "detail": signal.detail,
        "provisional": signal.provisional,
        "methodology": signal.methodology,
    }
    encoded = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


async def brand_today(session: AsyncSession, brand_id: UUID) -> date:
    """Today in the brand's time zone, which decides whether a window is still provisional
    (bug t2-9: it was the UTC day)."""
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    return datetime.now(UTC).astimezone(known_zone(brand.timezone)).date()


async def detect(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    today: date,
    realm: str = "live",
    data_source_id: UUID | None = None,
) -> Detection:
    comparison = await search_trends.compare(
        session, brand_id, today=today, realm=realm, data_source_id=data_source_id
    )
    kept = set(
        await session.scalars(
            select(TrendSignal.term).where(
                TrendSignal.brand_id == brand_id,
                TrendSignal.data_source_id == comparison.data_source_id,
                TrendSignal.current_end == comparison.current.end,
            )
        )
    )
    created: list[TrendSignal] = []
    unchanged = 0
    now = datetime.now(UTC)
    for trend in comparison.trends:
        if trend.term in kept:
            unchanged += 1
            continue
        signal = TrendSignal(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            source="search_console",
            data_source_id=comparison.data_source_id,
            term=trend.term,
            kind=trend.kind,
            measure="impressions",
            current_start=comparison.current.start,
            current_end=comparison.current.end,
            previous_start=comparison.previous.start,
            previous_end=comparison.previous.end,
            current_value=trend.current_value,
            current_days=trend.current_days,
            previous_value=trend.previous_value,
            previous_days=trend.previous_days,
            growth=trend.growth,
            growth_reason=trend.growth_reason,
            detail=trend.detail,
            provisional=comparison.provisional,
            methodology=comparison.methodology,
            status="new",
            data_realm=comparison.realm,
            computed_at=now,
        )
        session.add(signal)
        created.append(signal)
    if created:
        await session.flush()
        await audit.record(
            session,
            ctx,
            DETECTED,
            "brand",
            brand_id,
            {
                "data_source_id": str(comparison.data_source_id),
                "window": [
                    comparison.current.start.isoformat(),
                    comparison.current.end.isoformat(),
                ],
                "realm": comparison.realm,
                "methodology": comparison.methodology,
                "created": len(created),
                "unchanged": unchanged,
                "considered": comparison.considered,
            },
        )
    return Detection(comparison, created, unchanged)


async def detect_after_sync(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, data_source_id: UUID
) -> Detection | None:
    """After a Search Console query sync: the source's trends, or None while it has too few
    days (a new account) or no query rows. In a savepoint, so the sync is kept either way."""
    source = await session.get(DataSource, data_source_id)
    if source is None or source.brand_id != brand_id:
        return None
    try:
        async with session.begin_nested():
            return await detect(
                session,
                ctx,
                brand_id,
                today=await brand_today(session, brand_id),
                realm=source.data_realm,
                data_source_id=data_source_id,
            )
    except ProblemError as problem:
        if problem.code in ("not_enough_days", "no_query_data"):
            return None
        raise


async def signals(
    session: AsyncSession, brand_id: UUID, *, status: str | None = None, limit: int = 50
) -> list[TrendSignal]:
    query = select(TrendSignal).where(TrendSignal.brand_id == brand_id)
    if status is not None:
        query = query.where(TrendSignal.status == status)
    order = (TrendSignal.current_end.desc(), TrendSignal.current_value.desc(), TrendSignal.term)
    return list(await session.scalars(query.order_by(*order).limit(min(limit, MAX_LIST))))


async def get(session: AsyncSession, brand_id: UUID, signal_id: UUID) -> TrendSignal:
    signal = await session.get(TrendSignal, signal_id)
    if signal is None or signal.brand_id != brand_id:
        raise not_found("trend")
    return signal


def _set_status(signal: TrendSignal, ctx: OrgContext, status: str, reason: str | None) -> None:
    signal.status = status
    signal.status_reason = reason
    signal.status_changed_by = ctx.user_id
    signal.status_changed_at = datetime.now(UTC)


async def dismiss(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, signal_id: UUID, reason: str
) -> TrendSignal:
    signal = await get(session, brand_id, signal_id)
    if signal.status != "new":
        raise ProblemError(409, f"trend_{signal.status}", f"this trend is already {signal.status}")
    _set_status(signal, ctx, "dismissed", reason)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.trend_dismissed",
        "trend_signal",
        signal.id,
        {"brand_id": str(brand_id), "reason": reason},
    )
    return signal


async def use(
    session: AsyncSession, ctx: OrgContext, signal: TrendSignal, opportunity_id: UUID
) -> None:
    """The signal became an opportunity (called by ``mos.opportunities.trends``)."""
    _set_status(signal, ctx, "used", None)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.trend_used",
        "trend_signal",
        signal.id,
        {"brand_id": str(signal.brand_id), "opportunity_id": str(opportunity_id)},
    )


async def add_source(session: AsyncSession, ctx: OrgContext, signal: TrendSignal) -> ResearchSource:
    """The signal as a research source a finding can cite: computed from measured counts
    (A), at most B while the source may still revise them."""
    return await record_source(
        session,
        ctx,
        ResearchSource(
            organization_id=ctx.org_id,
            brand_id=signal.brand_id,
            kind="trend_signal",
            max_grade="B" if signal.provisional else "A",
            title=f"Search trend “{signal.term}”, {signal.current_start} to {signal.current_end}",
            publisher="Measurement (Search Console)",
            retrieved_at=signal.computed_at,
            content_hash=content_hash(signal),
            excerpt=sentence(signal),
            trend_signal_id=signal.id,
            data_realm=signal.data_realm,
            created_by_type="user" if ctx.actor_type == "user" else "agent",
            created_by_id=ctx.actor_id,
        ),
    )
