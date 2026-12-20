"""Daily spend checks (backlog 7.5.1, P7 exit criterion 2): each day an ad account's spend
is read, it is checked against what the product's reservations allowed; a day past the
organization's threshold alerts once (audited, on the brand's event stream, listed until a
person acknowledges it); spend the product never reserved is allowed nothing; a total
budget is checked over all its days."""

from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select

from mos.ads import spend_checks
from mos.ads.spend_checks import _Reserved, over_on
from mos.audit.models import AuditEvent
from mos.budget.exposure import Exposure
from mos.connectors.sdk import AdBudget
from mos.connectors.simulated.ads import _Campaign
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance import demotion
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_ad_campaigns import ZONE
from tests.test_ad_launch import attempt, budget, drafted, launched, system, twin
from tests.test_ad_outcomes import noon, sync_until
from tests.test_calendar import Team, team
from tests.test_publications import connect

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def running(
    t: Team, test_db: DbHandles, store: S3ObjectStore, **fields: Any
) -> tuple[dict[str, Any], dict[str, Any], str]:
    await budget(t, test_db)
    account, c = await drafted(t, test_db, **fields)
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, store, c) == "active"
    ref = (await t.call("viewer", "GET", f"/ad-campaigns/{c['id']}")).json()["platform_ref"]
    return account, c, str(ref)


async def checked(
    t: Team,
    test_db: DbHandles,
    store: S3ObjectStore,
    account: dict[str, Any],
    first: date,
    day: date,
    monkeypatch: pytest.MonkeyPatch,
) -> spend_checks.Checked:
    """The account's spend read up to ``day`` (the twin's clock at noon then), then checked."""
    await sync_until(t, test_db, store, account, first, day, monkeypatch)
    async with tenant_session(system(t), test_db.app_maker) as session:
        return await spend_checks.check(session, system(t), UUID(account["id"]), now=noon(day))


async def days_of(t: Team, account: dict[str, Any], **query: str) -> list[dict[str, Any]]:
    q = "&".join(f"{k}={v}" for k, v in {"integration_account_id": account["id"], **query}.items())
    r = await t.call("viewer", "GET", f"/spend-checks?{q}")
    assert r.status_code == 200, r.text
    out: list[dict[str, Any]] = r.json()
    return out


async def org_call(t: Team, who: str, method: str, path: str, body: Any = None) -> Response:
    return await t.client.request(
        method, f"/api/v1/orgs/{t.org}{path}", json=body, headers=auth(t.subs[who])
    )


async def counted(test_db: DbHandles, t: Team, model: Any, kind: str) -> int:
    column = model.action if model is AuditEvent else model.event_type
    async with tenant_session(system(t), test_db.app_maker) as session:
        n = await session.scalar(select(func.count()).select_from(model).where(column == kind))
    return int(n or 0)


async def test_a_day_past_what_was_reserved_alerts_once_until_acknowledged(
    t: Team,
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account, c, ref = await running(t, test_db, s3_store)
    first = date.fromisoformat(c["first_day"])
    done = await checked(
        t, test_db, s3_store, account, first, first + timedelta(days=4), monkeypatch
    )
    assert (done.days, done.alerted) == (4, 0)
    days = await days_of(t, account)
    assert [d["day"] for d in days] == [
        (first + timedelta(days=n)).isoformat() for n in (3, 2, 1, 0)
    ]
    # Meta may spend up to 25% over a daily budget of ₹2,000 on a day: ₹2,500 allowed.
    assert all(d["allowed_minor"] == 250_000 and d["over_minor"] == 0 for d in days)
    assert all(d["reported_minor"] <= d["allowed_minor"] for d in days)
    assert days[0]["campaigns"] == [
        {
            "campaign_ref": ref,
            "reported_minor": days[0]["reported_minor"],
            "allowed_minor": 250_000,
            "over_minor": 0,
            "reserved": True,
            "kind": "estimated",
        }
    ]
    assert days[-1]["kind"] == "confirmed"
    assert days[0]["threshold"] == {"amount_minor": 100, "percent": 1}
    assert await days_of(t, account, alerts="open") == []

    # The platform reports ₹3,000 more for the second day than the campaign could spend.
    late = first + timedelta(days=1)
    twin().discrepancy(account["account_ref"], ref, late, 300_000)
    done = await checked(
        t, test_db, s3_store, account, first, first + timedelta(days=5), monkeypatch
    )
    assert done.alerted == 1
    [alert] = await days_of(t, account, alerts="open")
    assert alert["day"] == late.isoformat()
    assert alert["over_minor"] == alert["reported_minor"] - 250_000 > 0
    assert alert["alerted_at"] is not None
    assert await counted(test_db, t, AuditEvent, spend_checks.DISCREPANCY) == 1
    assert await counted(test_db, t, OutboxEvent, spend_checks.DISCREPANCY) == 1
    # The alert is a demotion incident (8.4.2); everything here is at L1 already, so it is
    # recorded with nothing lowered and nobody is told twice.
    assert await counted(test_db, t, AuditEvent, demotion.DEMOTED) == 1
    assert await counted(test_db, t, OutboxEvent, demotion.DEMOTED) == 0

    # Read again: the numbers are kept current, the alert is not raised twice.
    done = await checked(
        t, test_db, s3_store, account, first, first + timedelta(days=6), monkeypatch
    )
    assert done.alerted == 0
    assert await counted(test_db, t, AuditEvent, spend_checks.DISCREPANCY) == 1
    assert await counted(test_db, t, AuditEvent, demotion.DEMOTED) == 1
    [again] = await days_of(t, account, alerts="open")
    assert again["kind"] == "confirmed"

    path = f"/spend-checks/{alert['id']}/acknowledge"
    note = {"note": "Meta billed a refund twice; support case 123 opened."}
    assert (await t.call("viewer", "POST", path, note)).status_code == 403
    r = await t.call("marketer", "POST", path, note)
    assert r.status_code == 200, r.text
    assert r.json()["acknowledgement"] == note["note"]
    assert r.json()["acknowledged_by"] is not None
    r = await t.call("marketer", "POST", path, note)
    assert (r.status_code, r.json()["code"]) == (409, "already_acknowledged")
    quiet = next(d for d in await days_of(t, account) if d["over_minor"] == 0)
    r = await t.call("marketer", "POST", f"/spend-checks/{quiet['id']}/acknowledge", note)
    assert (r.status_code, r.json()["code"]) == (409, "not_alerted")
    assert await days_of(t, account, alerts="open") == []
    assert [d["id"] for d in await days_of(t, account, alerts="all")] == [alert["id"]]
    assert await counted(test_db, t, AuditEvent, spend_checks.ACKNOWLEDGED) == 1

    other = await team(client, test_db)
    r = await other.call("viewer", "GET", f"/spend-checks?integration_account_id={account['id']}")
    assert r.status_code == 200
    assert r.json() == []
    r = await other.call("marketer", "POST", path, note)
    assert r.status_code == 404


async def test_the_organization_s_threshold_keeps_small_overspend_quiet(
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = {"amount_minor": 1_000_000, "percent": 50}
    r = await org_call(t, "marketer", "PUT", "/spend-alert-thresholds/INR", body)
    assert r.status_code == 403
    r = await org_call(t, "owner", "PUT", "/spend-alert-thresholds/INR", body)
    assert r.status_code == 200, r.text
    r = await org_call(t, "viewer", "GET", "/spend-alert-thresholds")
    assert [(x["currency"], x["amount_minor"], x["percent"]) for x in r.json()["thresholds"]] == [
        ("INR", 1_000_000, 50)
    ]
    assert await counted(test_db, t, AuditEvent, spend_checks.THRESHOLD_SET) == 1
    # Regression: changing a threshold that was already set answered 500 (the answer read
    # ``updated_at``, which the UPDATE had left unloaded) and the change was rolled back.
    r = await org_call(t, "owner", "PUT", "/spend-alert-thresholds/INR", {**body, "percent": 60})
    assert (r.status_code, r.json()["percent"]) == (200, 60)
    r = await org_call(t, "owner", "PUT", "/spend-alert-thresholds/INR", body)
    assert (r.status_code, r.json()["percent"]) == (200, 50)

    account, c, ref = await running(t, test_db, s3_store)
    first = date.fromisoformat(c["first_day"])
    # ₹3,000 over is less than ₹10,000: no alert, though the day is over.
    twin().discrepancy(account["account_ref"], ref, first, 300_000)
    done = await checked(
        t, test_db, s3_store, account, first, first + timedelta(days=2), monkeypatch
    )
    assert done.alerted == 0
    day = next(d for d in await days_of(t, account) if d["day"] == first.isoformat())
    assert day["over_minor"] > 0
    assert day["threshold"] == {"amount_minor": 1_000_000, "percent": 50}
    assert day["alerted_at"] is None


async def test_spend_the_product_never_reserved_is_allowed_nothing(
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A campaign someone made in the platform's own tool, after the account connected."""
    account = await connect(t, "simulated_meta_ads", f"ads-{UUID(t.org)}")
    first = date.today() + timedelta(days=2)
    found = twin()._account(account["account_ref"], "INR")
    found.campaigns.append(
        _Campaign(
            ref="1202000000999",
            name="Made in Ads Manager",
            objective="OUTCOME_TRAFFIC",
            first_day=first,
            last_day=first + timedelta(days=9),
            budgets=[(first, AdBudget("daily", 100_000))],
            status="active",
            on=[[first, None]],
        )
    )
    done = await checked(
        t, test_db, s3_store, account, first, first + timedelta(days=2), monkeypatch
    )
    assert (done.days, done.alerted) == (2, 2)
    days = await days_of(t, account, alerts="open")
    assert [(d["allowed_minor"], d["over_minor"] == d["reported_minor"] > 0) for d in days] == [
        (0, True),
        (0, True),
    ]
    assert days[0]["campaigns"][0]["reserved"] is False


async def test_a_total_budget_is_checked_over_all_its_days(
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account, c, ref = await running(
        t, test_db, s3_store, budget_kind="lifetime", budget_minor=1_000_000
    )
    first = date.fromisoformat(c["first_day"])
    # ₹9,000 more on the third day: within a day's most (the whole total), past the total.
    third = first + timedelta(days=2)
    twin().discrepancy(account["account_ref"], ref, third, 900_000)
    done = await checked(
        t, test_db, s3_store, account, first, first + timedelta(days=4), monkeypatch
    )
    # The third day goes past the total, and every day after it spends past it too.
    assert done.alerted == 2
    fourth, alert = await days_of(t, account, alerts="open")
    assert (alert["day"], fourth["day"]) == (
        third.isoformat(),
        (third + timedelta(days=1)).isoformat(),
    )
    days = {d["day"]: d for d in await days_of(t, account)}
    assert (
        days[first.isoformat()]["over_minor"]
        == days[(first + timedelta(days=1)).isoformat()]["over_minor"]
        == 0
    )
    spent = sum(days[(first + timedelta(days=n)).isoformat()]["reported_minor"] for n in range(3))
    assert alert["over_minor"] == spent - 1_000_000
    assert (
        days[(first + timedelta(days=3)).isoformat()]["over_minor"]
        == days[(first + timedelta(days=3)).isoformat()]["reported_minor"]
    )


def _daily(first: date, last: date, per_day: int, *, seq: int = 1, **fields: Any) -> _Reserved:
    days = (last - first).days + 1
    exposure = Exposure("INR", first, last, ZONE, per_day * days, per_day_minor=per_day, **fields)
    return _Reserved(seq, "committed", True, exposure, fields.get("replaces_from"))


def test_a_campaign_is_allowed_its_day_and_never_more_than_its_days_together() -> None:
    d = date(2090, 1, 1)
    rows = [_daily(d, d + timedelta(days=9), 100)]
    assert over_on(rows, {d: 100}, d) == (100, 0)
    assert over_on(rows, {d: 130}, d) == (100, 30)
    assert over_on([], {d: 70}, d) == (0, 70)
    # A raise from the third day replaces the first reservation from then.
    raised = [
        rows[0],
        _daily(
            d + timedelta(days=2),
            d + timedelta(days=9),
            150,
            seq=2,
            replaces_from=d + timedelta(days=2),
        ),
    ]
    assert over_on(raised, {d + timedelta(days=2): 150}, d + timedelta(days=2)) == (150, 0)
    assert over_on(raised, {d + timedelta(days=1): 150}, d + timedelta(days=1)) == (100, 50)
    # A total: each day may take all of it, but not more than all of it together.
    total = [
        _Reserved(
            1, "committed", True, Exposure("INR", d, d + timedelta(days=9), ZONE, 1_000), None
        )
    ]
    spent = {d: 600, d + timedelta(days=1): 300, d + timedelta(days=2): 300}
    assert over_on(total, spent, d + timedelta(days=1)) == (1_000, 0)
    assert over_on(total, spent, d + timedelta(days=2)) == (1_000, 200)
    # Without the days its reservations cover, nothing is said to be over.
    old = [_Reserved(1, "committed", True, None, None)]
    assert over_on(old, {d: 10**9}, d) == (None, 0)
