"""What Lead Hunter keeps about one person, as plain JSON (First Hello's proof copy, taken
just before ``erase_person``). Reads only."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.leads.booking_models import LeadBooking
from mos.leads.hunter import person_ref_of
from mos.leads.hunter_models import Lead, LeadSignal


def _iso(at: datetime | None) -> str | None:
    return at.isoformat() if at is not None else None


async def person_record(
    session: AsyncSession, brand_id: UUID, *, channel: str, author_ref: str
) -> dict[str, Any]:
    """The person's leads on this brand (usually one), each with its signals and calls,
    oldest first. Nothing is written. No money is kept about a lead, so none appears."""
    ref, _ = person_ref_of(channel, author_ref)
    leads = list(
        await session.scalars(
            select(Lead)
            .where(Lead.brand_id == brand_id, Lead.person_ref == ref)
            .order_by(Lead.first_seen_at, Lead.id)
        )
    )
    out: list[dict[str, Any]] = []
    for lead in leads:
        signals = await session.scalars(
            select(LeadSignal)
            .where(LeadSignal.lead_id == lead.id)
            .order_by(LeadSignal.at, LeadSignal.id)
        )
        calls = await session.scalars(
            select(LeadBooking)
            .where(LeadBooking.lead_id == lead.id)
            .order_by(LeadBooking.starts_at, LeadBooking.id)
        )
        out.append(
            {
                "id": str(lead.id),
                "channel": lead.channel,
                "name": lead.display_name,
                "contact_id": str(lead.contact_id) if lead.contact_id else None,
                "first_seen_at": _iso(lead.first_seen_at),
                "last_signal_at": _iso(lead.last_signal_at),
                "stage": lead.stage,
                "stage_by": lead.stage_by,
                "stage_reason": lead.stage_reason,
                "staged_at": _iso(lead.staged_at),
                "need": lead.need,
                "timing": lead.timing,
                "budget": lead.budget,
                "note": lead.note,
                "follow_up_at": _iso(lead.follow_up_at),
                "follow_up_note": lead.follow_up_note,
                "data_realm": lead.data_realm,
                "signals": [
                    {
                        "kind": s.kind,
                        "source": s.source,
                        "at": _iso(s.at),
                        "excerpt": s.excerpt,
                        "matched": list(s.matched),
                    }
                    for s in signals
                ],
                "calls": [
                    {
                        "starts_at": _iso(c.starts_at),
                        "ends_at": _iso(c.ends_at),
                        "status": c.status,
                        "via": c.via,
                        "name": c.name,
                        "email": c.email,
                        "phone": c.phone,
                        "note": c.note,
                        "booked_at": _iso(c.created_at),
                        "cancelled_at": _iso(c.cancelled_at),
                        "cancel_reason": c.cancel_reason,
                    }
                    for c in calls
                ],
            }
        )
    return {"channel": channel, "author_ref": author_ref, "leads": out}
