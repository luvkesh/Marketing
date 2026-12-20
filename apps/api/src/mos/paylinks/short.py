"""Short addresses (backlog P.1.5, ADR-028): ``<site>/l/<code>``.

The long public addresses carry a signed token that names the organization, which is why
they need no table shared between tenants and why they are 64 characters long. A short
address is an 8-character code in ``short_address``, a tenant table like any other (its own
``organization_id`` and row security). The one thing that crosses tenants is the lookup of a
single code by someone who is not signed in: the database function ``mos_short_address``
answers for exactly one code, so nobody can list codes through it. The long addresses keep
working; a short one is made with each new link and never changes.
"""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.paylinks.models import CODE_LENGTH, ShortAddress
from mos.paylinks.service import ALPHABET, new_code

Kind = Literal["go", "bio", "pay"]


@dataclass(frozen=True, slots=True)
class Found:
    org_id: UUID
    kind: Kind
    target_id: UUID


def well_formed(code: str) -> bool:
    return len(code) == CODE_LENGTH and all(c in ALPHABET for c in code)


async def ensure(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, kind: Kind, target_id: UUID
) -> str:
    """The short code of this address, made (and audited) the first time it is asked for."""
    where = (ShortAddress.kind == kind, ShortAddress.target_id == target_id)
    existing = await session.scalar(select(ShortAddress.code).where(*where))
    if existing is not None:
        return existing
    for _ in range(8):
        row = ShortAddress(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            code=new_code(),
            kind=kind,
            target_id=target_id,
        )
        try:
            async with session.begin_nested():
                session.add(row)
                await session.flush()
        except IntegrityError:
            # Either the code is taken (by any organization: draw another) or a request
            # running beside this one made the address first (use that one).
            existing = await session.scalar(select(ShortAddress.code).where(*where))
            if existing is not None:
                return existing
            continue
        await audit.record(
            session,
            ctx,
            "short_address.created",
            "short_address",
            row.id,
            {
                "brand_id": str(brand_id),
                "kind": kind,
                "target_id": str(target_id),
                "code": row.code,
            },
        )
        return row.code
    raise RuntimeError("no free short code found")  # pragma: no cover - 32^8 codes


async def codes(session: AsyncSession, kind: Kind, target_ids: list[UUID]) -> dict[UUID, str]:
    """The short codes these addresses have, in the session's organization."""
    if not target_ids:
        return {}
    rows = await session.execute(
        select(ShortAddress.target_id, ShortAddress.code).where(
            ShortAddress.kind == kind, ShortAddress.target_id.in_(target_ids)
        )
    )
    return {target: code for target, code in rows}


async def find(maker: async_sessionmaker[AsyncSession], code: str) -> Found | None:
    """Whose address a code is. Runs before any organization is known, so it asks the
    database function, which answers for this one code only."""
    if not well_formed(code):
        return None
    async with maker() as session, session.begin():
        row = (
            await session.execute(
                text("SELECT organization_id, kind, target_id FROM mos_short_address(:code)"),
                {"code": code},
            )
        ).first()
    return None if row is None else Found(row.organization_id, row.kind, row.target_id)
