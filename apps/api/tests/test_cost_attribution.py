"""Cost attribution (backlog 2.7.1): model calls carry what they are attributed to, and every
grouping of the cost report adds up to the ledger (acceptance: totals reconcile)."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.model_gateway.costs import GROUPS
from mos.model_gateway.models import ModelUsage
from mos.model_gateway.types import Message, ModelRequest
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client
from tests.test_agent_runtime import NARRATIVE
from tests.test_agent_tasks import new_task, run, services, system
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org
from tests.test_model_gateway import Scripted, done

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


def today() -> date:
    return datetime.now(UTC).date()


async def ledger(test_db: DbHandles, org: Org, **where: Any) -> list[ModelUsage]:
    async with tenant_session(system(org), test_db.app_maker) as session:
        rows = await session.scalars(select(ModelUsage).filter_by(**where))
        return list(rows)


async def report(
    api: AsyncClient, org: Org, sub: str | None = None, **params: Any
) -> dict[str, Any]:
    query = {"start": str(today()), "end": str(today()), **params}
    r = await api.get(f"{org.base}/costs", params=query, headers=auth(sub or org.owner))
    assert r.status_code == 200, r.text
    return dict(r.json())


async def an_unattributed_call(test_db: DbHandles, org: Org) -> None:
    """A direct gateway call, as the guideline proposals make: no agent, no task."""
    gateway = services(Scripted(done(NARRATIVE))).gateway
    ctx = system(org)
    request = ModelRequest("default", "Answer.", (Message("user", "How did we do?"),))
    async with tenant_session(ctx, test_db.app_maker) as session:
        await gateway.generate(session, ctx, request, brand_id=org.brand_id)


async def test_agent_calls_are_attributed_and_every_grouping_adds_up(
    client: AsyncClient,
    test_db: DbHandles,
    org: Org,
) -> None:
    task_id = await new_task(test_db, org)
    outcome = await run(test_db, org, task_id, services(Scripted(done(NARRATIVE))))
    assert outcome.task_state == "qa_review"
    (row,) = await ledger(test_db, org, task_id=task_id)
    assert (row.department, row.agent_ref, row.workflow_key) == (
        "analytics",
        "d10.data_analyst@1",
        "weekly_review",
    )
    assert row.workflow_instance_id is not None
    assert row.cost_nanos > 0
    await an_unattributed_call(test_db, org)

    async with tenant_session(system(org), test_db.app_maker) as session:
        total = await session.scalar(
            select(func.sum(ModelUsage.cost_nanos)).where(ModelUsage.organization_id == org.org_id)
        )
    for group_by in GROUPS:
        found = await report(client, org, group_by=group_by)
        (usd,) = found["totals"]
        assert (usd["currency"], usd["cost_nanos"]) == ("USD", total), group_by
        assert sum(line["cost_nanos"] for line in found["lines"]) == total, group_by
        assert sum(line["attempts"] for line in found["lines"]) == usd["attempts"] == 2
        assert (found["classification"], found["source"]) == ("calculated", "model_usage")

    by_department = {line["key"]: line for line in (await report(client, org))["lines"]}
    assert set(by_department) == {"analytics", None}
    assert by_department["analytics"]["cost_nanos"] == row.cost_nanos
    agents = await report(client, org, group_by="agent")
    assert {line["key"] for line in agents["lines"]} == {"d10.data_analyst@1", None}
    days = await report(client, org, group_by="day")
    assert [line["key"] for line in days["lines"]] == [str(today())]
    yesterday = str(today() - timedelta(days=1))
    before = await report(client, org, start=yesterday, end=yesterday)
    assert (before["totals"], before["lines"]) == ([], [])


async def test_members_limited_to_brands_see_only_their_brands(
    client: AsyncClient,
    test_db: DbHandles,
    org: Org,
) -> None:
    await an_unattributed_call(test_db, org)
    ctx = system(org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        # An organization-wide call (no brand), recorded directly in the ledger.
        session.add(
            ModelUsage(
                id=uuid7(),
                organization_id=org.org_id,
                brand_id=None,
                generation_id=uuid7(),
                attempt=1,
                task_type="analysis",
                provider="anthropic",
                model="claude-opus-5-5",
                effort="medium",
                routing_version=1,
                status="succeeded",
                cost_nanos=7,
                currency="USD",
                price_version=1,
                latency_ms=1,
                requested_by_type="system",
            )
        )
    whole = await report(client, org)
    assert whole["limited_to_brands"] is False
    brand_only = await report(client, org, brand_id=str(org.brand_id))
    assert whole["totals"][0]["cost_nanos"] == brand_only["totals"][0]["cost_nanos"] + 7

    analyst, _ = await add_member(test_db, org.org_id, org.owner_id, "analyst", [org.brand_id])
    limited = await report(client, org, analyst)
    assert limited["limited_to_brands"] is True
    assert limited["totals"] == brand_only["totals"]
    other = await client.get(
        f"{org.base}/costs",
        params={"start": str(today()), "end": str(today()), "brand_id": str(uuid7())},
        headers=auth(analyst),
    )
    assert other.status_code == 404


async def test_report_periods_are_checked(
    client: AsyncClient,
    org: Org,
) -> None:
    base = f"{org.base}/costs"
    for start, end in (
        (date(2026, 12, 2), date(2026, 12, 1)),
        (date(2025, 1, 1), date(2026, 1, 2)),
        # Bug t6-3: the last day there is overflowed; far future and past are refused.
        (date(9999, 12, 31), date(9999, 12, 31)),
        (today() + timedelta(days=2), today() + timedelta(days=3)),
        (date(1, 1, 1), date(1, 1, 2)),
    ):
        r = await client.get(
            base, params={"start": str(start), "end": str(end)}, headers=auth(org.owner)
        )
        assert (r.status_code, r.json()["code"]) == (422, "invalid_period")
    unknown = await client.get(
        base,
        params={"start": "2026-12-01", "end": "2026-12-01", "group_by": "colour"},
        headers=auth(org.owner),
    )
    assert unknown.status_code == 422


async def test_other_organizations_costs_are_invisible(
    client: AsyncClient,
    test_db: DbHandles,
    org: Org,
) -> None:
    await an_unattributed_call(test_db, org)
    stranger = await make_org(client)
    theirs = await report(client, stranger)
    assert theirs["totals"] == []
    peeking = await client.get(
        f"{org.base}/costs",
        params={"start": str(today()), "end": str(today())},
        headers=auth(stranger.owner),
    )
    assert peeking.status_code in (403, 404)
