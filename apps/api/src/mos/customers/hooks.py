"""What runs after a batch of orders arrives (the signed orders API): referrals are matched
and settled, and loyalty points accrue. Both are idempotent, so a batch sent again changes
nothing."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.db import OrgContext
from mos.customers import loyalty, referrals


async def after_orders(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> None:
    await referrals.match(session, ctx, brand_id)
    await loyalty.accrue(session, ctx, brand_id)
