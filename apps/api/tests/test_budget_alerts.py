"""Budget threshold alerts: told once at 50, 80 and 100 percent, to the budget's managers."""

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.alerts.models import Alert
from mos.core.db import tenant_session
from mos.governance import budget_alerts
from tests.conftest import DbHandles
from tests.helpers import add_member, first_brand, make_client, new_org, new_sub, user_id_of
from tests.test_api_governance import Org, submit
from tests.test_budget_reservations import ads, budget, spend

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def _org(client: AsyncClient) -> Org:
    owner = new_sub()
    created = await new_org(client, owner)
    brand = await first_brand(client, owner, created["id"])
    return Org(owner, UUID(created["id"]), UUID(brand), await user_id_of(client, owner))


async def _alerts(test_db: DbHandles, o: Org) -> list[tuple[UUID, str, str, str]]:
    async with tenant_session(o.ctx(), test_db.app_maker) as session:
        rows = await session.scalars(
            select(Alert).where(Alert.kind == "budget_limit").order_by(Alert.created_at, Alert.id)
        )
        return [(a.user_id, a.title, a.body, a.source_key) for a in rows]


async def test_managers_are_told_once_as_a_budget_passes_each_threshold(
    client: AsyncClient, test_db: DbHandles
) -> None:
    o = await _org(client)
    admin_sub, _ = await add_member(test_db, o.org_id, o.owner_id, "admin", None)
    admin = await user_id_of(client, admin_sub)
    await add_member(test_db, o.org_id, o.owner_id, "marketer", None)
    b = await budget(test_db, o, hard=False)  # 10,000 for January 2027

    # 40%: nobody is told.
    await submit(test_db, o, ads(o, "p-1", spend(total=4_000)))
    assert await _alerts(test_db, o) == []

    # 60%: the managers are told, the owner who asked for the spend too (news about the
    # budget, not about their own action); never a marketer.
    await submit(test_db, o, ads(o, "p-2", spend(total=2_000)))
    told = await _alerts(test_db, o)
    assert sorted((u, t) for u, t, _, _ in told) == sorted(
        [(admin, "Half of a budget is used"), (o.owner_id, "Half of a budget is used")]
    )
    assert told[0][2] == "Paid media: 60% of its limit is used or held."
    assert told[0][3] == f"budget:{b.id}:2027-01-01:50"

    # 65%: the same threshold is not told twice.
    await submit(test_db, o, ads(o, "p-3", spend(total=500)))
    assert len(await _alerts(test_db, o)) == 2

    # 105%, straight past 80: the limit is told.
    await submit(test_db, o, ads(o, "p-4", spend(total=4_000)))
    titles = [t for u, t, _, _ in await _alerts(test_db, o) if u == admin]
    assert titles == ["Half of a budget is used", "A budget has reached its limit"]

    # Looking again changes nothing, and another organization has none of it.
    async with tenant_session(o.ctx(), test_db.app_maker) as session:
        assert await budget_alerts.after_use(session, o.ctx()) == 0
    other = await _org(client)
    assert await _alerts(test_db, other) == []


async def test_a_business_with_one_manager_hears_of_its_own_budget(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """The only manager caused the spend: they are still told the budget passed 50%."""
    o = await _org(client)
    await budget(test_db, o, hard=False)
    await submit(test_db, o, ads(o, "p-1", spend(total=6_000)))
    told = await _alerts(test_db, o)
    assert [(u, t) for u, t, _, _ in told] == [(o.owner_id, "Half of a budget is used")]
