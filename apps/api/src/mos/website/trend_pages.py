"""Trend pages (backlog 6.9.2): a new page drafted from approved content whose calendar
entry plans a ``trend`` opportunity. Its checks (``mos.website.checks``, after the others)
read what this module gathers: the trend's search and the site's average position for it,
the texts of the site's pages as last read and of the other pages the product made for it,
and how many trend pages of the site were asked to publish in the last 24 hours (published
or on their way).
"""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Final
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.storage import ObjectStore
from mos.creative.models import ChannelAdaptation
from mos.opportunities.models import ContentOpportunity
from mos.planning.models import CalendarEntry
from mos.research.models import ResearchCapture, ResearchSiteRead, ResearchSource, TrendSignal
from mos.website.checks import TrendFacts, parse
from mos.website.models import IN_FLIGHT, Site, SiteChange

MAX_PAGES: Final = 300
MAX_TEXT_BYTES: Final = 256 * 1024
QUOTA_HOURS: Final = 24
# Changes whose text is on the site, or about to be.
ON_SITE: Final = ("approved", *IN_FLIGHT, "published")
# Trend pages that count against the quota once asked to publish.
COUNTED: Final = (*IN_FLIGHT, "published")


def _trend_changes() -> Select[UUID]:
    """Site changes drafted from content planned for a trend opportunity."""
    return (
        select(SiteChange.id)
        .join(ChannelAdaptation, ChannelAdaptation.id == SiteChange.adaptation_id)
        .join(CalendarEntry, CalendarEntry.id == ChannelAdaptation.calendar_entry_id)
        .join(ContentOpportunity, ContentOpportunity.id == CalendarEntry.opportunity_id)
        .where(ContentOpportunity.kind == "trend")
    )


async def trend_of(session: AsyncSession, row: SiteChange) -> TrendSignal | None:
    if row.kind != "new" or row.adaptation_id is None:
        return None
    signal: TrendSignal | None = await session.scalar(
        select(TrendSignal)
        .join(ContentOpportunity, ContentOpportunity.trend_signal_id == TrendSignal.id)
        .join(CalendarEntry, CalendarEntry.opportunity_id == ContentOpportunity.id)
        .join(ChannelAdaptation, ChannelAdaptation.calendar_entry_id == CalendarEntry.id)
        .where(ChannelAdaptation.id == row.adaptation_id)
    )
    return signal


def _position(signal: TrendSignal) -> Decimal | None:
    value = signal.detail.get("current", {}).get("position")
    try:
        return None if value is None else Decimal(str(value))
    except InvalidOperation:
        return None


async def _site_pages(
    session: AsyncSession, store: ObjectStore, site: Site
) -> list[tuple[str, str]] | None:
    read = await session.scalar(
        select(ResearchSiteRead)
        .where(
            ResearchSiteRead.brand_id == site.brand_id,
            ResearchSiteRead.domain == site.domain,
            ResearchSiteRead.status == "read",
        )
        .order_by(ResearchSiteRead.finished_at.desc())
        .limit(1)
    )
    if read is None:
        return None
    rows = (
        await session.execute(
            select(ResearchCapture.url, ResearchSource.text_storage_key)
            .join(ResearchSource, ResearchSource.id == ResearchCapture.source_id)
            .where(
                ResearchCapture.site_read_id == read.id,
                ResearchCapture.status == "captured",
                ResearchSource.text_storage_key.is_not(None),
            )
            .order_by(ResearchCapture.url)
            .limit(MAX_PAGES)
        )
    ).all()
    pages: list[tuple[str, str]] = []
    for url, key in rows:
        if key is None:
            continue
        text = (await store.read(key, MAX_TEXT_BYTES)).decode("utf-8", errors="replace")
        pages.append((url, text))
    return pages


def _text(change: SiteChange) -> str:
    fields = change.fields
    return " ".join(
        [fields.get("title", ""), parse(fields.get("body", "")).text, fields.get("excerpt", "")]
    )


async def _made(session: AsyncSession, site: Site, row: SiteChange) -> list[tuple[str, str]]:
    others: Sequence[SiteChange] = list(
        await session.scalars(
            select(SiteChange)
            .where(
                SiteChange.site_id == site.id,
                SiteChange.id != row.id,
                SiteChange.status.in_(ON_SITE),
                SiteChange.kind != "rollback",
            )
            .order_by(SiteChange.created_at.desc())
            .limit(MAX_PAGES)
        )
    )
    return [(o.url or f"https://{site.domain}{o.path}", _text(o)) for o in others]


async def facts(
    session: AsyncSession, store: ObjectStore, site: Site, row: SiteChange
) -> TrendFacts | None:
    """None when the change is not a trend page."""
    signal = await trend_of(session, row)
    if signal is None:
        return None
    pages = await _site_pages(session, store, site)
    since = datetime.now(UTC) - timedelta(hours=QUOTA_HOURS)
    recent = await session.scalar(
        select(func.count()).where(
            SiteChange.id.in_(_trend_changes()),
            SiteChange.site_id == site.id,
            SiteChange.id != row.id,
            SiteChange.requested_at >= since,
            SiteChange.status.in_(COUNTED),
        )
    )
    return TrendFacts(
        term=signal.term,
        position=_position(signal),
        window=f"{signal.current_start} to {signal.current_end}",
        pages=None if pages is None else pages + await _made(session, site, row),
        recent=int(recent or 0),
    )
