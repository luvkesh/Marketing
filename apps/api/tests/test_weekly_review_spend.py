"""The weekly review's ad spend (tester-d #4, #5): a week holding days the platform still
estimates is provisional, and a brand with no spend and no orders in either week gets both
facts as unavailable with the reason, never left out."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from typing import Any

import pytest
from httpx import AsyncClient

from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.marketing_review import service
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_api_governance import Org
from tests.test_budget_spend import connect
from tests.test_budget_spend import org as org
from tests.test_commercial import spend

pytestmark = pytest.mark.integration

# Wednesday 16 Dec 2026 in Kolkata: the review is of 7 to 13 Dec, against 30 Nov to 6 Dec.
NOW = datetime(2026, 12, 16, 6, 30, tzinfo=UTC)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def review(test_db: DbHandles, o: Org, realm: str = "live") -> dict[str, Any]:
    ctx = o.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        row, _ = await service.make(session, ctx, o.brand_id, realm=realm, now=NOW)
        assert row is not None
        return {f["key"]: f for f in row.facts}


async def test_spend_the_platform_still_estimates_is_provisional(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    meta = await connect(client, org)
    await spend(test_db, org, meta, ("m1", date(2026, 12, 1), 200_000))
    # Read on 14 Dec: 13 Dec is still inside the platform's three days of corrections.
    await spend(
        test_db,
        org,
        meta,
        ("m1", date(2026, 12, 8), 100_000),
        ("m1", date(2026, 12, 13), 50_000),
        today=date(2026, 12, 14),
    )
    spent = (await review(test_db, org))["spend:INR"]
    now, before = spent["this_week"], spent["week_before"]
    assert (now["value"], now["provisional"]) == ("1500.00", True)
    assert now["notes"] == [service.ESTIMATE_NOTE]
    assert (before["value"], before["provisional"]) == ("2000.00", False)
    assert (spent["change"]["value"], spent["change"]["provisional"]) == ("-25.0", True)


async def test_no_spend_and_no_orders_in_either_week_are_unavailable(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    facts = await review(test_db, org)
    for key, field in (("spend:INR", "this_week"), ("orders:INR", "this_week")):
        assert key in facts, sorted(facts)
        assert facts[key]["week_before"]["status"] == "unavailable"
        assert facts[key][field]["status"] == "unavailable"
        assert facts[key][field]["reason"]
        assert facts[key]["change"]["status"] == "unavailable"
    assert facts["orders:INR"]["value_this_week"]["status"] == "unavailable"


async def test_late_spend_makes_the_week_s_review_again_in_place(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    """A review made before the platform reported a day is made again, in place and
    audited, when it is asked for again; with nothing new it is kept as it was."""
    from sqlalchemy import select

    from mos.audit.models import AuditEvent

    meta = await connect(client, org)
    await spend(test_db, org, meta, ("m1", date(2026, 12, 8), 100_000))
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        first, made = await service.make(session, ctx, org.brand_id, now=NOW)
        assert first is not None
        first_id = first.id
        assert made == "made"
    async with tenant_session(ctx, test_db.app_maker) as session:
        same, kept = await service.make(session, ctx, org.brand_id, now=NOW)
        assert (same is not None and same.id, kept) == (first_id, "kept")
    # The platform reports 9 Dec late.
    await spend(test_db, org, meta, ("m1", date(2026, 12, 9), 50_000))
    async with tenant_session(ctx, test_db.app_maker) as session:
        again, remade = await service.make(session, ctx, org.brand_id, now=NOW)
        assert again is not None
        assert (again.id, remade) == (first_id, "remade")
        spent = {f["key"]: f for f in again.facts}["spend:INR"]
        assert spent["this_week"]["value"] == "1500.00"
        events = (
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == service.REMADE)
                .order_by(AuditEvent.seq)
            )
        ).all()
        assert [e.data["changed"] for e in events] == [["spend:INR"]]
    # A week with no review is never made by a refresh.
    async with tenant_session(ctx, test_db.app_maker) as session:
        none, outcome = await service.make(
            session, ctx, org.brand_id, today=date(2026, 12, 9), create=False
        )
        assert (none, outcome) == (None, "kept")
