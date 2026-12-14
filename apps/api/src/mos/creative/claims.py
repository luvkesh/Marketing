"""Which approved claims creative content may use (backlog 4.1.1, 4.1.2, 4.4.1)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.brand.models import ApprovedClaim
from mos.core.errors import not_found
from mos.planning.calendar import zone
from mos.tenancy.models import Brand


@dataclass(frozen=True)
class Unusable:
    claim_id: UUID
    reason: str  # not_found, not_approved, not_yet_valid, expired

    def as_json(self) -> dict[str, str]:
        return {"claim_id": str(self.claim_id), "reason": self.reason}


async def by_id(session: AsyncSession, ids: set[UUID]) -> dict[UUID, ApprovedClaim]:
    if not ids:
        return {}
    rows = await session.scalars(select(ApprovedClaim).where(ApprovedClaim.id.in_(ids)))
    return {c.id: c for c in rows}


async def today(session: AsyncSession, brand_id: UUID) -> date:
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    return datetime.now(UTC).astimezone(zone(brand)).date()


async def unusable(
    session: AsyncSession,
    brand_id: UUID,
    claim_ids: Sequence[UUID],
    *,
    planned_day: date,
    today: date,
) -> list[Unusable]:
    """The claims a brief may not name: not the brand's, not approved, not valid yet on the
    planned day, or expired by the later of today and the planned day."""
    if not claim_ids:
        return []
    rows = await session.scalars(
        select(ApprovedClaim).where(
            ApprovedClaim.id.in_(claim_ids), ApprovedClaim.brand_id == brand_id
        )
    )
    found = {c.id: c for c in rows}
    until = max(today, planned_day)
    out: list[Unusable] = []
    for claim_id in claim_ids:
        claim = found.get(claim_id)
        if claim is None:
            out.append(Unusable(claim_id, "not_found"))
        elif claim.status != "approved":
            out.append(Unusable(claim_id, "not_approved"))
        elif claim.valid_from is not None and claim.valid_from > planned_day:
            out.append(Unusable(claim_id, "not_yet_valid"))
        elif claim.valid_to is not None and claim.valid_to < until:
            out.append(Unusable(claim_id, "expired"))
    return out
