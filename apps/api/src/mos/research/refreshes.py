"""Pages that lost search clicks or position: refresh proposals (backlog 6.10.2).

Detection computes them in code (``mos.measurement.page_declines``) from the per-page
Search Console numbers measurement stores, and keeps each once per source, page and window
with the numbers of both windows. It runs after each Search Console page sync and when a
person asks. A proposal can be dismissed with a reason, or cited as research and made into
a ``refresh`` opportunity (``mos.opportunities.refreshes``). Nothing here calls a model.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.measurement import page_declines
from mos.measurement.models import DataSource
from mos.measurement.page_declines import Comparison
from mos.research.models import PageRefreshSignal, ResearchSource
from mos.research.service import record_source

DETECTED = "research.page_refreshes_detected"
MAX_LIST = 200


@dataclass(frozen=True)
class Detection:
    comparisons: list[Comparison]
    created: list[PageRefreshSignal]
    # Proposals of these windows that were already kept.
    unchanged: int


def percent(change: Decimal) -> str:
    """Change -0.5 → "-50"; whole percent, half to even (display only)."""
    return str((change * 100).quantize(Decimal(1)))


def _number(value: int | Decimal | None) -> str:
    return "unavailable" if value is None else str(value)


def sentence(signal: PageRefreshSignal) -> str:
    """The before and after numbers the proposal rests on, in words, from what is stored."""
    before = f"{signal.previous_start} to {signal.previous_end}"
    after = f"{signal.current_start} to {signal.current_end}"
    clicks = f"clicks went from {signal.clicks_before} to {signal.clicks_after}"
    if signal.click_change is not None:
        clicks += f" ({percent(signal.click_change)}%)"
    position = (
        f"average position went from {_number(signal.position_before)} to "
        f"{_number(signal.position_after)}"
    )
    impressions = (
        f"impressions went from {_number(signal.impressions_before)} to "
        f"{_number(signal.impressions_after)}"
    )
    lost = " and ".join(
        what
        for what, yes in (("clicks", signal.clicks_lost), ("position", signal.position_lost))
        if yes
    )
    return (
        f"Search Console numbers for {signal.url}, {before} against {after}: {clicks}; "
        f"{position} (a larger number is lower on the page); {impressions}. "
        f"It lost {lost}."
    )


def values_of(decline: page_declines.Decline) -> dict[str, Any]:
    return {
        "before": [v.model_dump(mode="json") for v in decline.before],
        "after": [v.model_dump(mode="json") for v in decline.after],
    }


def content_hash(signal: PageRefreshSignal) -> str:
    content = {
        "source": signal.source,
        "data_source_id": str(signal.data_source_id),
        "url": signal.url,
        "windows": [
            d.isoformat()
            for d in (
                signal.previous_start,
                signal.previous_end,
                signal.current_start,
                signal.current_end,
            )
        ],
        "lost": [signal.clicks_lost, signal.position_lost],
        "values": signal.values,
        "click_change": None if signal.click_change is None else str(signal.click_change),
        "position_change": None if signal.position_change is None else str(signal.position_change),
        "provisional": signal.provisional,
        "methodology": signal.methodology,
    }
    encoded = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _signal(
    ctx: OrgContext,
    brand_id: UUID,
    comparison: Comparison,
    decline: page_declines.Decline,
    now: datetime,
) -> PageRefreshSignal:
    return PageRefreshSignal(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        source="search_console",
        data_source_id=comparison.data_source_id,
        url=decline.url,
        clicks_lost=decline.clicks_lost,
        position_lost=decline.position_lost,
        current_start=comparison.current.start,
        current_end=comparison.current.end,
        previous_start=comparison.previous.start,
        previous_end=comparison.previous.end,
        clicks_before=decline.clicks_before,
        clicks_after=decline.clicks_after,
        impressions_before=decline.impressions_before,
        impressions_after=decline.impressions_after,
        position_before=decline.position_before,
        position_after=decline.position_after,
        click_change=decline.click_change,
        click_change_reason=decline.click_change_reason,
        position_change=decline.position_change,
        position_change_reason=decline.position_change_reason,
        values=values_of(decline),
        provisional=comparison.provisional,
        methodology=comparison.methodology,
        status="new",
        data_realm=comparison.realm,
        computed_at=now,
    )


async def detect(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    today: date,
    realm: str = "live",
    data_source_id: UUID | None = None,
) -> Detection:
    """Each source's pages that lost clicks or position over its newest 28 days."""
    found = await page_declines.sources(
        session, brand_id, realm=realm, data_source_id=data_source_id
    )
    if not found:
        raise ProblemError(
            409, "no_page_data", "there are no Search Console page numbers for this brand"
        )
    comparisons: list[Comparison] = []
    created: list[PageRefreshSignal] = []
    unchanged = 0
    now = datetime.now(UTC)
    for source in found:
        comparison = await page_declines.compare(session, brand_id, source, today=today)
        comparisons.append(comparison)
        kept = set(
            await session.scalars(
                select(PageRefreshSignal.url).where(
                    PageRefreshSignal.brand_id == brand_id,
                    PageRefreshSignal.data_source_id == source.id,
                    PageRefreshSignal.current_end == comparison.current.end,
                )
            )
        )
        for decline in comparison.declines:
            if decline.url in kept:
                unchanged += 1
                continue
            signal = _signal(ctx, brand_id, comparison, decline, now)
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
                "realm": realm,
                "methodology": page_declines.METHODOLOGY,
                "sources": [
                    {
                        "data_source_id": str(c.data_source_id),
                        "window": [c.current.start.isoformat(), c.current.end.isoformat()],
                        "considered": c.considered,
                        "incomplete": c.incomplete,
                    }
                    for c in comparisons
                ],
                "created": len(created),
                "unchanged": unchanged,
            },
        )
    return Detection(comparisons, created, unchanged)


async def detect_after_sync(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, data_source_id: UUID
) -> Detection | None:
    """After a Search Console page sync: the source's declines, or None while it has no page
    numbers. In a savepoint, so the sync is kept either way."""
    source = await session.get(DataSource, data_source_id)
    if source is None or source.brand_id != brand_id:
        return None
    try:
        async with session.begin_nested():
            return await detect(
                session,
                ctx,
                brand_id,
                today=datetime.now(UTC).date(),
                realm=source.data_realm,
                data_source_id=data_source_id,
            )
    except ProblemError as problem:
        if problem.code == "no_page_data":
            return None
        raise


async def signals(
    session: AsyncSession, brand_id: UUID, *, status: str | None = None, limit: int = 50
) -> list[PageRefreshSignal]:
    query = select(PageRefreshSignal).where(PageRefreshSignal.brand_id == brand_id)
    if status is not None:
        query = query.where(PageRefreshSignal.status == status)
    order = (
        PageRefreshSignal.current_end.desc(),
        (PageRefreshSignal.clicks_after - PageRefreshSignal.clicks_before).asc(),
        PageRefreshSignal.url,
        PageRefreshSignal.id,
    )
    return list(await session.scalars(query.order_by(*order).limit(min(limit, MAX_LIST))))


async def get(session: AsyncSession, brand_id: UUID, signal_id: UUID) -> PageRefreshSignal:
    signal = await session.get(PageRefreshSignal, signal_id)
    if signal is None or signal.brand_id != brand_id:
        raise not_found("page refresh")
    return signal


def _set_status(
    signal: PageRefreshSignal, ctx: OrgContext, status: str, reason: str | None
) -> None:
    signal.status = status
    signal.status_reason = reason
    signal.status_changed_by = ctx.user_id
    signal.status_changed_at = datetime.now(UTC)


def refuse_unless_new(signal: PageRefreshSignal) -> None:
    if signal.status != "new":
        raise ProblemError(
            409, f"refresh_{signal.status}", f"this page refresh is already {signal.status}"
        )


async def dismiss(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, signal_id: UUID, reason: str
) -> PageRefreshSignal:
    signal = await get(session, brand_id, signal_id)
    refuse_unless_new(signal)
    _set_status(signal, ctx, "dismissed", reason)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.page_refresh_dismissed",
        "page_refresh_signal",
        signal.id,
        {"brand_id": str(brand_id), "reason": reason},
    )
    return signal


async def use(
    session: AsyncSession, ctx: OrgContext, signal: PageRefreshSignal, opportunity_id: UUID
) -> None:
    """The proposal became an opportunity (called by ``mos.opportunities.refreshes``)."""
    _set_status(signal, ctx, "used", None)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.page_refresh_used",
        "page_refresh_signal",
        signal.id,
        {"brand_id": str(signal.brand_id), "opportunity_id": str(opportunity_id)},
    )


async def add_source(
    session: AsyncSession, ctx: OrgContext, signal: PageRefreshSignal
) -> ResearchSource:
    """The proposal as a research source a finding can cite: computed from measured counts
    (A), at most B while the source may still revise them."""
    return await record_source(
        session,
        ctx,
        ResearchSource(
            organization_id=ctx.org_id,
            brand_id=signal.brand_id,
            kind="page_refresh_signal",
            max_grade="B" if signal.provisional else "A",
            title=(
                f"Search numbers of {signal.url}, {signal.previous_start} to {signal.current_end}"
            )[:300],
            publisher="Measurement (Search Console)",
            retrieved_at=signal.computed_at,
            content_hash=content_hash(signal),
            excerpt=sentence(signal),
            page_refresh_signal_id=signal.id,
            data_realm=signal.data_realm,
            created_by_type="user" if ctx.actor_type == "user" else "agent",
            created_by_id=ctx.actor_id,
        ),
    )
