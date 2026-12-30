"""Lead Hunter's interface for other modules (First Hello's reply step, the morning page).

``mos.leads`` sits above ``mos.community`` in the layers, so code in ``mos.community`` cannot
call this; a Temporal activity in ``mos.orchestration``, ``mos.inbox`` or a router can."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext
from mos.leads import booking, hunter, records
from mos.leads.hunter_models import Lead


async def note_signal(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    comment_id: UUID,
    reason: str,
    now: datetime,
) -> Lead:
    """Note that the comment or message ``comment_id`` shows buying intent (``reason`` in a
    sentence, for the person who checks the lead). Code still decides the stage."""
    return await hunter.note_signal(
        session, ctx, brand_id, comment_id=comment_id, reason=reason, now=now
    )


async def note_contact_signal(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    contact_id: UUID,
    kind: str,
    source_id: UUID,
    reason: str,
    now: datetime,
    publication_id: UUID | None = None,
) -> Lead:
    """Note a buying sign about one of the brand's contacts: ``kind`` is ``quiz_completed``
    (Quiz Hook, ``source_id`` = the quiz response), ``ad_form`` or ``ad_chat`` (Chat-Click
    Ads, ``source_id`` = the ad lead). Idempotent on (kind, source_id). The caller commits."""
    return await hunter.note_contact_signal(
        session,
        ctx,
        brand_id,
        contact_id=contact_id,
        kind=kind,
        source_id=source_id,
        reason=reason,
        now=now,
        publication_id=publication_id,
    )


async def booking_link_for(
    session: AsyncSession,
    brand_id: UUID,
    *,
    channel: str,
    author_ref: str,
    settings: Settings | None = None,
) -> str | None:
    """The booking page to offer in a reply to the author of a comment or message, or None.

    Only while the brand takes calls, for a lead the stage rule or a person put in
    "checking" or "ready to buy" (not one just watching, already booked, won or lost).
    Reads only. ``author_ref`` and ``channel`` are the comment's own."""
    person_ref, _ = hunter.person_ref_of(channel, author_ref)
    lead = await session.scalar(
        select(Lead).where(Lead.brand_id == brand_id, Lead.person_ref == person_ref)
    )
    if lead is None or lead.stage not in booking.OFFER_STAGES:
        return None
    _, times = await booking.times_of(session, brand_id)
    if not times.taking:
        return None
    return booking.url_for(settings or get_settings(), lead)


async def erase_person(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, *, channel: str, author_ref: str
) -> int:
    """Erase what Lead Hunter keeps about the person who wrote as ``author_ref`` on
    ``channel`` (a comment row's channel: instagram, facebook, instagram_dm, messenger, or
    whatsapp). Call it before the comment rows are erased, while ``author_ref`` still names
    them. Runs in your transaction, never commits, raises on failure; returns the number of
    leads erased. The caller checks who may erase."""
    return await hunter.erase_person(session, ctx, brand_id, channel=channel, author_ref=author_ref)


async def person_record(
    session: AsyncSession, brand_id: UUID, *, channel: str, author_ref: str
) -> dict[str, Any]:
    """What Lead Hunter keeps about that person, as plain JSON ({"leads": [...]}, each with
    its signals and calls; ISO times). Reads only: take it just before ``erase_person``."""
    return await records.person_record(session, brand_id, channel=channel, author_ref=author_ref)
