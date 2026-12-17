"""Creative fatigue after syncs (backlog 8.3.2): a post built to tire is found once, a
stable one is not, missing days are never zeros, ad campaigns without reach cannot be
judged, demo stays apart, a person acknowledges or dismisses, other organizations see
nothing."""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.measurement import fatigue
from mos.measurement.models import DataSource
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import auth, first_brand, new_org, new_sub
from tests.test_api_measurement import client, obs, source  # noqa: F401

pytestmark = pytest.mark.integration

POSTED = date(2026, 11, 1)
DAYS = 15


@dataclass(frozen=True)
class Shape:
    clicks_added: list[int]
    reach: list[int]


def snapshots(
    post: str,
    shape: Shape,
    *,
    engagements_added: int = 50,
    skip: set[int] | None = None,
    withheld: set[int] | None = None,
) -> list[dict[str, Any]]:
    """Daily lifetime snapshots of one post: 1,000 more impressions a day, the given clicks
    added per day (index 0 is the first day's total) and lifetime reach."""
    clicks_added, reach = shape.clicks_added, shape.reach
    out: list[dict[str, Any]] = []
    clicks = engagements = 0
    for k in range(len(clicks_added)):
        clicks += clicks_added[k]
        engagements += engagements_added
        if skip and k in skip:
            continue
        day = POSTED + timedelta(days=k)
        common = {
            "entity_type": "post",
            "entity_id": post,
            "grain": "lifetime",
            "period_start": str(POSTED),
            "period_end": str(day),
        }
        numbers: dict[str, int | None] = {
            "impressions": 1000 * (k + 1),
            "reach": None if withheld and k in withheld else reach[k],
            "clicks": clicks,
            "engagements": engagements,
        }
        for metric, value in numbers.items():
            row = {**common, "metric_key": metric, "value": value}
            if value is None:
                row["value_status"] = "withheld"
            out.append(row)
    return out


# Built to tire: clicks per 1,000 new impressions fall from 30 to 16 while reach grows
# slower than impressions (each person sees it more often).
TIRING = Shape(
    clicks_added=[30 - k for k in range(DAYS)],
    reach=[1000 + 400 * k for k in range(DAYS)],
)
# Stable: clicks per day wobble around 20 and reach keeps pace with impressions.
STABLE = Shape(
    clicks_added=[20 + (k * 5) % 3 - 1 for k in range(DAYS)],
    reach=[700 * (k + 1) for k in range(DAYS)],
)


async def setup(c: AsyncClient) -> tuple[str, str, str]:
    owner = new_sub()
    org = await new_org(c, owner)
    brand_id = await first_brand(c, owner, org["id"])
    return owner, org["id"], f"/api/v1/orgs/{org['id']}/brands/{brand_id}"


async def send(c: AsyncClient, base: str, sub: str, source_id: str, rows: list[Any]) -> Any:
    last = max(date.fromisoformat(r["period_end"]) for r in rows)
    body = {
        "idempotency_key": f"run-{new_sub()}",
        "window_start": str(POSTED),
        "window_end": str(last),
        "observations": rows,
    }
    r = await c.post(
        f"{base}/measurement/sources/{source_id}/sync-runs", json=body, headers=auth(sub)
    )
    assert r.status_code == 201, r.text
    return r.json()


async def listed(c: AsyncClient, base: str, sub: str, **params: Any) -> list[dict[str, Any]]:
    r = await c.get(f"{base}/fatigue", params=params, headers=auth(sub))
    assert r.status_code == 200, r.text
    return list(r.json())


async def checked(
    c: AsyncClient, base: str, sub: str, source_id: str, post: str, kpi: str = "ctr"
) -> dict[str, Any]:
    params = {"data_source_id": source_id, "entity_id": post, "kpi": kpi}
    r = await c.get(f"{base}/fatigue/check", params=params, headers=auth(sub))
    assert r.status_code == 200, r.text
    return dict(r.json())


async def test_a_post_built_to_tire_is_found_once(
    client: AsyncClient,  # noqa: F811
    test_db: DbHandles,
) -> None:
    owner, org_id, base = await setup(client)
    src = await source(client, base, owner, channel="instagram")
    run = await send(client, base, owner, src["id"], snapshots("tiring", TIRING))

    [found] = await listed(client, base, owner)
    assert (found["entity_type"], found["entity_id"], found["kpi"]) == ("post", "tiring", "ctr")
    assert (found["first_day"], found["last_day"], found["days_used"]) == (
        str(POSTED + timedelta(days=1)),
        str(POSTED + timedelta(days=DAYS - 1)),
        DAYS - 1,
    )
    assert (found["method"], found["status"], found["data_realm"]) == ("fatigue@1", "new", "live")
    assert found["evidence"] == "observational"
    assert found["sync_run_id"] == run["id"]
    assert float(found["rate_slope"]) < 0 < float(found["frequency_slope"])
    assert float(found["rate_p_value"]) < 0.05
    assert float(found["frequency_p_value"]) < 0.05
    # Day 1 added 29 clicks on 1,000 impressions: 2.9%; the last day 16: 1.6%.
    assert found["series"]["rates"][0] == "2.900000"
    assert found["series"]["rates"][-1] == "1.600000"
    assert found["rate_start"]["value"] == "2.9"
    assert found["rate_end"]["value"] == "1.6"
    assert found["rate_start"]["classification"] == "estimated"
    assert found["frequency_start"]["unit"] == "ratio"
    # 2,000 impressions over 1,400 people; 15,000 over 6,600.
    assert found["frequency_start"]["value"] == "1.428571"
    assert found["frequency_end"]["classification"] == "calculated"
    assert found["summary"].startswith(
        "People are tiring of this: its click-through rate fell from about 2.90% to 1.60% "
        "over 14 days"
    )
    assert "saw it 1.4 to 2.3 times each on average" in found["summary"]
    assert "have not proven" in found["summary"]
    # Engagements kept pace, so the engagement rate is not tiring.
    er = await checked(client, base, owner, src["id"], "tiring", "er_impressions")
    assert (er["status"], er["fatigued"]) == ("ok", False)

    # Judging the same run again stores nothing new; audited and emitted once.
    ctx = OrgContext(org_id=UUID(org_id), actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await session.get(DataSource, UUID(src["id"]))
        assert row is not None
        again = await fatigue.detect_for_run(session, ctx, row, UUID(run["id"]))
        assert again.detected == []
        assert [j.fatigued for _, _, j in again.judged] == [True, False]
        audits = list(
            await session.scalars(
                select(AuditEvent.action).where(AuditEvent.entity_id == UUID(found["id"]))
            )
        )
        events = list(
            await session.scalars(
                select(OutboxEvent.event_type).where(OutboxEvent.entity_id == UUID(found["id"]))
            )
        )
    assert audits == ["measurement.fatigue.detected"]
    assert events == ["measurement.fatigue.detected"]


async def test_a_stable_post_is_not_tiring(client: AsyncClient) -> None:  # noqa: F811
    owner, _, base = await setup(client)
    src = await source(client, base, owner, channel="instagram")
    await send(client, base, owner, src["id"], snapshots("steady", STABLE))
    assert await listed(client, base, owner) == []
    body = await checked(client, base, owner, src["id"], "steady")
    assert (body["status"], body["fatigued"], len(body["days"])) == ("ok", False, DAYS - 1)
    assert body["summary"] is None


async def test_missing_days_are_never_zero(client: AsyncClient) -> None:  # noqa: F811
    owner, _, base = await setup(client)
    src = await source(client, base, owner, channel="instagram")
    # Every other snapshot missing: no day has the day before it, so nothing can be judged
    # (as zeros, every other day would look like a collapse and a recovery).
    alternate = snapshots("gappy", TIRING, skip={k for k in range(DAYS) if k % 2})
    await send(client, base, owner, src["id"], alternate)
    body = await checked(client, base, owner, src["id"], "gappy")
    assert (body["status"], body["fatigued"], body["days"]) == ("unavailable", False, [])
    assert body["reason"].startswith("thin history: 0 of the 28 days")
    assert await listed(client, base, owner) == []

    # One snapshot missing and one reach withheld: those days are left out, the rest judged.
    holes = snapshots("holes", TIRING, skip={7}, withheld={10})
    await send(client, base, owner, src["id"], holes)
    body = await checked(client, base, owner, src["id"], "holes")
    used = [d["day"] for d in body["days"]]
    left_out = {str(POSTED + timedelta(days=k)) for k in (7, 8, 10)}
    assert len(used) == DAYS - 1 - 3
    assert not left_out & set(used)
    assert body["fatigued"] is True
    [found] = await listed(client, base, owner)
    assert found["entity_id"] == "holes"
    assert found["days_used"] == DAYS - 4


async def test_an_ad_campaign_without_reach_cannot_be_judged(
    client: AsyncClient,  # noqa: F811
) -> None:
    owner, _, base = await setup(client)
    src = await source(client, base, owner, channel="meta_ads")
    rows = []
    for k in range(DAYS):
        day = POSTED + timedelta(days=k)
        for metric, value in (("impressions", 1000), ("clicks", 30 - k)):
            rows.append(obs(metric, value, day, entity_type="ad_campaign", entity_id="c1"))
    await send(client, base, owner, src["id"], rows)
    params = {"data_source_id": src["id"], "entity_id": "c1", "entity_type": "ad_campaign"}
    r = await client.get(f"{base}/fatigue/check", params=params, headers=auth(owner))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "unavailable"
    assert "report no reach" in r.json()["reason"]
    assert await listed(client, base, owner) == []


async def test_demo_acknowledge_dismiss_and_other_organizations(
    client: AsyncClient,  # noqa: F811
) -> None:
    owner, _, base = await setup(client)
    demo = await source(client, base, owner, kind="simulated", channel="instagram")
    await send(client, base, owner, demo["id"], snapshots("demo-post", TIRING))
    live = await source(client, base, owner, channel="instagram")
    await send(client, base, owner, live["id"], snapshots("live-post", TIRING))
    [shown] = await listed(client, base, owner, realm="demo")
    assert (shown["entity_id"], shown["data_realm"]) == ("demo-post", "demo")
    assert len(await listed(client, base, owner)) == 2
    [kept] = await listed(client, base, owner, realm="live")

    # Another organization sees nothing and cannot act on it or read the source.
    other, _, other_base = await setup(client)
    assert await listed(client, other_base, other) == []
    r = await client.post(
        f"{other_base}/fatigue/{kept['id']}/acknowledge", json={}, headers=auth(other)
    )
    assert r.status_code == 404, r.text
    params = {"data_source_id": live["id"], "entity_id": "live-post"}
    r = await client.get(f"{other_base}/fatigue/check", params=params, headers=auth(other))
    assert r.status_code == 404, r.text

    r = await client.post(
        f"{base}/fatigue/{kept['id']}/acknowledge",
        json={"note": "new creative"},
        headers=auth(owner),
    )
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["note"]) == ("acknowledged", "new creative")
    r = await client.post(f"{base}/fatigue/{kept['id']}/acknowledge", json={}, headers=auth(owner))
    assert (r.status_code, r.json()["code"]) == (409, "already_acknowledged")
    r = await client.post(f"{base}/fatigue/{shown['id']}/dismiss", json={}, headers=auth(owner))
    assert r.status_code == 422
    r = await client.post(
        f"{base}/fatigue/{shown['id']}/dismiss", json={"note": "demo"}, headers=auth(owner)
    )
    assert r.json()["status"] == "dismissed"
    assert [f["status"] for f in await listed(client, base, owner, status="new")] == []
