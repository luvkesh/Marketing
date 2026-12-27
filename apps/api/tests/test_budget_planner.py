"""The budget planner (backlog H.4.1, H.4.2): a response curve per channel from the brand's
own spend and reported counts (too little history is unavailable, never zero), and saved
"what if" scenarios whose forecasts are labelled ``forecast`` with a range and the curve
they used. A scenario never changes a budget."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from mos.budget.models import Budget
from mos.budget_planner import curves
from mos.connectors.sdk import ObservationDraft, SyncResult, SyncWindow
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.measurement import service as measurement
from mos.measurement.models import DataSource
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client
from tests.test_api_governance import Org
from tests.test_budget_spend import AdAccount, connect, read, record
from tests.test_budget_spend import org as org

D0 = date(2026, 1, 1)


def test_a_curve_finds_diminishing_returns_and_needs_fourteen_days() -> None:
    spend = {D0 + timedelta(days=i): 1_000 + 400 * i for i in range(30)}
    counts = {d: Decimal(round(3 * s**0.6)) for d, s in spend.items()}
    found = curves.fit("meta_ads", spend, counts)
    assert isinstance(found, curves.Curve)
    assert abs(found.b - 0.6) < 0.02
    assert found.quality == "good"
    assert (found.days, found.min_daily_minor, found.max_daily_minor) == (30, 1_000, 12_600)

    few = curves.fit("google_ads", dict(list(spend.items())[:13]), counts)
    assert isinstance(few, curves.NoCurve)
    assert "13 days" in few.reason
    # A day with spend but no reported count is left out, not read as zero.
    gaps = curves.fit("meta_ads", spend, {d: c for d, c in counts.items() if d.day % 3 == 0})
    assert isinstance(gaps, curves.NoCurve)

    week = curves.forecast(found, 7 * 5_000, 7)
    assert week.low <= week.mid <= week.high
    assert abs(week.mid - 7 * (3 * 5_000**0.6 - 1)) / week.mid < 0.05
    assert week.notes == []
    assert curves.forecast(found, 0, 7) == curves.Forecast(
        0, 0, 0, ["No spend, so nothing is forecast."]
    )
    stretch = curves.forecast(found, 7 * 40_000, 7)
    assert "stretch" in stretch.notes[0]
    # Doubling the spend brings less than double: returns diminish.
    assert curves.forecast(found, 14 * 5_000, 7).mid < 2 * week.mid


def test_more_spend_never_bringing_more_is_held_and_said() -> None:
    spend = {D0 + timedelta(days=i): 1_000 + 100 * i for i in range(20)}
    counts = {d: Decimal(100 - i) for i, d in enumerate(spend)}
    found = curves.fit("meta_ads", spend, counts)
    assert isinstance(found, curves.Curve)
    assert found.b == curves.MIN_B
    assert "did not bring more" in found.notes[0]
    flat = curves.fit("meta_ads", dict.fromkeys(spend, 5_000), counts)
    assert isinstance(flat, curves.NoCurve)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def days_back(n: int) -> list[date]:
    yesterday = datetime.now(UTC).astimezone(ZoneInfo("Asia/Kolkata")).date() - timedelta(days=1)
    return [yesterday - timedelta(days=i) for i in range(n)]


async def history(
    test_db: DbHandles,
    store: S3ObjectStore,
    o: Org,
    acct: AdAccount,
    days: list[date],
    exponent: float,
) -> None:
    """Spend in the ledger and clicks as the platform reported them, one per day."""
    amounts = {d: 2_000 + 37_000 * (i % 9) // 8 for i, d in enumerate(days)}
    today = max(days) + timedelta(days=1)
    await record(test_db, o, acct, read(today, *(("c1", d, a) for d, a in amounts.items())))
    drafts = tuple(
        ObservationDraft(
            "clicks",
            d,
            d,
            "day",
            value=round(4 * a**exponent),
            channel=acct.channel,
        )
        for d, a in amounts.items()
    )
    ctx = o.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        source = await session.get(DataSource, UUID(acct.raw["data_source_id"]))
        assert source is not None
        raw = json.dumps({"days": [str(d) for d in days]}).encode()
        await measurement.ingest_connector_sync(
            session,
            ctx,
            store,
            source,
            resource="planner_test",
            window=SyncWindow(min(days), max(days)),
            result=SyncResult(raw, "application/json", drafts),
        )


async def ask(client: AsyncClient, o: Org, body: dict[str, Any], sub: str | None = None) -> Any:
    return await client.post(
        f"{o.base}/brands/{o.brand_id}/budget-scenarios",
        json={"currency": "INR", "realm": "demo", **body},
        headers=auth(sub or o.owner),
    )


@pytest.mark.integration
async def test_scenarios_forecast_each_channel_from_its_own_curve_and_never_add_unknowns(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore, org: Org
) -> None:
    meta = await connect(client, org, "simulated_meta_ads")
    google = await connect(client, org, "simulated_google_ads")
    await history(test_db, s3_store, org, meta, days_back(40), 0.6)
    await history(test_db, s3_store, org, google, days_back(10), 0.8)

    r = await client.get(
        f"{org.base}/brands/{org.brand_id}/budget-planner/curves",
        params={"currency": "INR", "realm": "demo"},
        headers=auth(org.owner),
    )
    assert r.status_code == 200, r.text
    found = {c["channel"]: c for c in r.json()["curves"]}
    assert found["meta_ads"]["status"] == "ok"
    assert found["meta_ads"]["quality"] == "good"
    assert abs(float(found["meta_ads"]["returns"]) - 0.6) < 0.05
    assert found["meta_ads"]["days"] == 40
    assert (found["google_ads"]["status"], found["google_ads"]["days"]) == ("unavailable", 10)

    # Moving more than a channel spends is refused.
    r = await ask(
        client,
        org,
        {"move": {"from_channel": "meta_ads", "to_channel": "google_ads", "amount_minor": 10**12}},
    )
    assert (r.status_code, r.json()["code"]) == (422, "not_enough_spend")
    r = await ask(
        client,
        org,
        {"name": "More on Meta", "move": {"to_channel": "meta_ads", "amount_minor": 1_000_000}},
    )
    assert r.status_code == 201, r.text
    s = r.json()
    rows = {c["channel"]: c for c in s["channels"]}
    m = rows["meta_ads"]
    assert m["planned_minor"] == m["baseline_minor"] + 1_000_000
    base, plan = m["baseline_forecast"], m["planned_forecast"]
    assert (base["classification"], plan["classification"]) == ("forecast", "forecast")
    assert plan["context"]["method"] == "curve@1"
    assert int(plan["context"]["low"]) <= int(plan["value"]) <= int(plan["context"]["high"])
    assert int(plan["value"]) > int(base["value"])
    assert plan["period"][0] > s["history_last"]
    g = rows["google_ads"]
    assert g["planned_forecast"]["status"] == "unavailable"
    assert "10 days" in g["planned_forecast"]["reason"]
    # Google still spends, with no curve: no total, rather than a total that leaves it out.
    assert s["planned_total"]["status"] == "unavailable"
    assert "google_ads" in s["planned_total"]["reason"]

    # A split that leaves Google out has a total of the curves it used.
    split = await ask(client, org, {"plan": [{"channel": "meta_ads", "amount_minor": 600_000}]})
    assert split.status_code == 201, split.text
    out = split.json()
    planned_total = out["planned_total"]
    assert planned_total["status"] == "ok", planned_total
    assert (
        planned_total["value"]
        == {c["channel"]: c for c in out["channels"]}["meta_ads"]["planned_forecast"]["value"]
    )
    assert out["baseline_total"]["status"] == "unavailable"
    assert out["planned_total_minor"] == 600_000

    # Platform-reported conversions are never added across platforms.
    conv = await ask(
        client, org, {"metric": "conversions", "plan": [{"channel": "meta_ads", "amount_minor": 1}]}
    )
    assert conv.status_code == 201, conv.text
    assert "never added" in conv.json()["planned_total"]["reason"]

    # Saved as asked; nothing about budgets changed.
    listed = await client.get(
        f"{org.base}/brands/{org.brand_id}/budget-scenarios", headers=auth(org.owner)
    )
    assert [x["name"] for x in listed.json()] == ["Budget plan", "Budget plan", "More on Meta"]
    one = await client.get(
        f"{org.base}/brands/{org.brand_id}/budget-scenarios/{s['id']}", headers=auth(org.owner)
    )
    assert one.json() == s
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        assert await session.scalar(select(func.count()).select_from(Budget)) == 0


@pytest.mark.integration
async def test_viewers_read_scenarios_and_only_planners_ask(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    viewer, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer")
    body = {"plan": [{"channel": "meta_ads", "amount_minor": 500_000}]}
    r = await ask(client, org, body, viewer)
    assert r.status_code == 403
    r = await ask(client, org, body)
    assert r.status_code == 201, r.text
    nothing = r.json()
    # No history at all: the forecast says why instead of showing zero.
    assert nothing["channels"][0]["planned_forecast"]["status"] == "unavailable"
    assert nothing["planned_total"]["status"] == "unavailable"
    # And no spend in the history is an unknown baseline, not a confident "no spend" (t-d #6).
    base = nothing["channels"][0]["baseline_forecast"]
    assert (base["status"], base["classification"]) == ("unavailable", "unavailable")
    assert "no baseline" in base["reason"]
    assert nothing["baseline_total"]["status"] == "unavailable"
    seen = await client.get(
        f"{org.base}/brands/{org.brand_id}/budget-scenarios/{nothing['id']}",
        headers=auth(viewer),
    )
    assert seen.status_code == 200
