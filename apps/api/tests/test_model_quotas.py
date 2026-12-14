"""Model spend quotas (backlog 2.1.3): limits per organization and period, a typed error once
spend reaches a limit, and only owners change limits."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.model_gateway import quota, routing
from mos.model_gateway.providers.fake import FakeProvider
from mos.model_gateway.service import Gateway
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org
from tests.test_model_gateway import (
    BACKUP_PRICES,
    PRICES,
    REQUEST,
    ROUTES,
    Scripted,
    done,
    ledger,
)

# Opus 5.5: 10,000 input tokens at $4 and 100 output tokens at $20 per million = 4.2 cents.
CALL_NANOS = 10_000 * 4_000 + 100 * 20_000


def test_periods_are_utc_days_and_months() -> None:
    # 02:00 on 1 January in India is still 31 December in UTC.
    late = datetime(2027, 1, 1, 2, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    assert quota.window("day", late) == (
        datetime(2026, 12, 31, tzinfo=UTC),
        datetime(2027, 1, 1, tzinfo=UTC),
    )
    assert quota.window("month", late) == (
        datetime(2026, 12, 1, tzinfo=UTC),
        datetime(2027, 1, 1, tzinfo=UTC),
    )
    assert quota.window("month", datetime(2026, 2, 14, 9, tzinfo=UTC))[1] == datetime(
        2026, 3, 1, tzinfo=UTC
    )


def test_limits_convert_exactly_and_defaults_agree_with_settings() -> None:
    assert quota.to_nanos(2_500, "USD") == 25 * 10**9
    settings = Settings(environment="ci")
    defaults = quota.QuotaDefaults()
    assert (settings.model_daily_quota_minor, settings.model_monthly_quota_minor) == (
        defaults.day_minor,
        defaults.month_minor,
    )
    with pytest.raises(ValueError, match="same currency"):
        Gateway(
            {"fake": FakeProvider()},
            routing.fake_table(),
            PRICES,
            quotas=quota.QuotaDefaults(currency="EUR"),
        )


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


async def generate(test_db: DbHandles, org: Org, primary: Scripted) -> Any:
    gateway = Gateway({"anthropic": primary, "backup": Scripted()}, ROUTES, BACKUP_PRICES)
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await gateway.generate(session, ctx, REQUEST)


async def set_limit(test_db: DbHandles, ctx: OrgContext, period: Any, limit: int) -> None:
    async with tenant_session(ctx, test_db.app_maker) as session:
        await quota.set_quota(session, ctx, period, limit, "USD", "test limit")


async def statuses(test_db: DbHandles, org: Org, now: datetime | None = None) -> Any:
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        return {s.period: s for s in await quota.statuses(session, ctx, quota.QuotaDefaults(), now)}


@pytest.mark.integration
async def test_spend_over_a_limit_is_refused_with_a_typed_error(
    test_db: DbHandles, org: Org
) -> None:
    await set_limit(test_db, org.ctx(), "day", 1)  # one cent
    primary = Scripted(done(input_tokens=10_000, output_tokens=100), done())
    first = await generate(test_db, org, primary)
    assert (first.status, first.cost_nanos) == ("succeeded", CALL_NANOS)
    # The first call was under the limit when it started; it is not a reservation.
    with pytest.raises(quota.QuotaExceededError) as exc:
        await generate(test_db, org, primary)
    status = exc.value.status
    assert (status.period, status.limit_minor, status.used_nanos) == ("day", 1, CALL_NANOS)
    assert status.resets_at == quota.window("day", datetime.now(UTC))[1]
    assert len(primary.calls) == 1  # no provider call and no ledger row for the refusal
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        count = await session.scalar(text("SELECT count(*) FROM model_usage"))
    assert count == 1
    # Spend from earlier periods does not count.
    later = await statuses(test_db, org, datetime.now(UTC) + timedelta(days=40))
    assert (later["day"].used_nanos, later["month"].used_nanos) == (0, 0)


@pytest.mark.integration
async def test_a_zero_limit_turns_model_calls_off(test_db: DbHandles, org: Org) -> None:
    await set_limit(test_db, org.ctx(), "month", 0)
    with pytest.raises(quota.QuotaExceededError) as exc:
        await generate(test_db, org, Scripted(done()))
    assert exc.value.status.period == "month"
    # The newest limit applies.
    await set_limit(test_db, org.ctx(), "month", 100)
    assert (await generate(test_db, org, Scripted(done()))).status == "succeeded"


@pytest.mark.integration
async def test_quotas_and_spend_are_per_organization(
    test_db: DbHandles, client: AsyncClient, org: Org
) -> None:
    generation = await generate(
        test_db, org, Scripted(done(input_tokens=10_000, output_tokens=100))
    )
    await set_limit(test_db, org.ctx(), "day", 1)
    other = await make_org(client)
    theirs = await statuses(test_db, other)
    assert (theirs["day"].source, theirs["day"].used_nanos) == ("default", 0)
    assert await ledger(test_db, other, generation.generation_id) == []
    assert (await generate(test_db, other, Scripted(done()))).status == "succeeded"
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        with pytest.raises(DBAPIError, match="permission denied"):
            await session.execute(text("UPDATE model_quota SET limit_minor = 999999"))


@pytest.mark.integration
async def test_only_people_change_quotas(test_db: DbHandles, org: Org) -> None:
    agent = OrgContext(
        org_id=org.org_id,
        actor_type="agent",
        actor_id=org.owner_id,
        user_id=None,
        role="owner",
        permissions=org.ctx().permissions,
    )
    with pytest.raises(quota.QuotaChangeError, match="only a person"):
        await set_limit(test_db, agent, "day", 1_000_000)


# --- API -----------------------------------------------------------------------------------


async def test_quotas_show_the_defaults_and_spend(client: AsyncClient, org: Org) -> None:
    r = await client.get(f"{org.base}/model-quotas", headers=auth(org.owner))
    assert r.status_code == 200, r.text
    day, month = r.json()
    assert (day["period"], day["limit_minor"], day["currency"], day["source"]) == (
        "day",
        2_500,
        "USD",
        "default",
    )
    assert (day["used_nanos"], day["exceeded"], day["set_by"]) == (0, False, None)
    assert (month["period"], month["limit_minor"]) == ("month", 50_000)


async def test_owners_set_limits_and_each_change_is_audited(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    url = f"{org.base}/model-quotas/day"
    first = await client.put(
        url, json={"limit_minor": 1_000, "reason": "pilot month"}, headers=auth(org.owner)
    )
    assert first.status_code == 200, first.text
    body = first.json()
    assert (body["limit_minor"], body["source"], body["reason"]) == (
        1_000,
        "organization",
        "pilot month",
    )
    assert body["set_by"] == str(org.owner_id)
    second = await client.put(
        url, json={"limit_minor": 0, "reason": "pause AI spend"}, headers=auth(org.owner)
    )
    assert (second.json()["limit_minor"], second.json()["exceeded"]) == (0, True)
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        events = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "model.quota_set")
                .order_by(AuditEvent.seq)
            )
        )
    assert [(e.data["limit_minor"], e.data["previous_limit_minor"]) for e in events] == [
        (1_000, None),
        (0, 1_000),
    ]


@pytest.mark.parametrize(
    "body",
    [
        {"limit_minor": -1, "reason": "negative"},
        {"limit_minor": 100, "currency": "EUR", "reason": "no FX yet"},
        {"limit_minor": 100},
        {"limit_minor": 100, "reason": "extra", "hard": False},
    ],
)
async def test_quota_changes_are_validated(
    client: AsyncClient, org: Org, body: dict[str, Any]
) -> None:
    r = await client.put(f"{org.base}/model-quotas/day", json=body, headers=auth(org.owner))
    assert r.status_code == 422
    week = await client.put(
        f"{org.base}/model-quotas/week",
        json={"limit_minor": 1, "reason": "weekly"},
        headers=auth(org.owner),
    )
    assert week.status_code == 422


@pytest.mark.parametrize("role", ["admin", "marketer", "approver", "analyst", "viewer"])
async def test_only_owners_change_limits(
    client: AsyncClient, test_db: DbHandles, org: Org, role: str
) -> None:
    member, _ = await add_member(test_db, org.org_id, org.owner_id, role)
    r = await client.put(
        f"{org.base}/model-quotas/month",
        json={"limit_minor": 10**9, "reason": "more please"},
        headers=auth(member),
    )
    assert r.status_code == 403
    assert (await client.get(f"{org.base}/model-quotas", headers=auth(member))).status_code == 200


async def test_brand_limited_owners_cannot_change_org_limits(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    owner, _ = await add_member(test_db, org.org_id, org.owner_id, "owner", [org.brand_id])
    r = await client.put(
        f"{org.base}/model-quotas/day",
        json={"limit_minor": 10**6, "reason": "brand owner"},
        headers=auth(owner),
    )
    assert r.status_code == 403
