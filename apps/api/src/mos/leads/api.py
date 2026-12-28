"""Lead Hunter's interface for other modules (First Hello's reply step, the morning page).

``mos.leads`` sits above ``mos.community`` in the layers, so code in ``mos.community`` cannot
call this; a Temporal activity in ``mos.orchestration``, ``mos.inbox`` or a router can."""

from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.db import OrgContext
from mos.leads import hunter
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
