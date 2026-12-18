"""Anomaly detection after syncs (backlog 8.3.1): an injected spike is found once per series
and day, missing days are never zeros, demo stays apart, a person acknowledges or
dismisses, and other organizations see nothing."""

from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.measurement import anomalies
from mos.measurement.models import DataSource, MetricAnomaly, MetricObservation
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, new_org, new_sub, user_id_of
from tests.test_api_measurement import client, obs, source, upload  # noqa: F401

pytestmark = pytest.mark.integration

SPIKE = date(2026, 11, 30)


def history(days: int = 40, end: date = SPIKE, skip: set[date] | None = None) -> list[Any]:
    """Sessions around 100 for the days before ``end``."""
    out = []
    for k in range(days, 0, -1):
        d = end - timedelta(days=k)
        if skip and d in skip:
            continue
        out.append(obs("sessions", 95 + (k * 7) % 11, d))
    return out


async def setup(c: AsyncClient) -> tuple[str, str, str, str]:
    owner = new_sub()
    org = await new_org(c, owner)
    brand_id = await first_brand(c, owner, org["id"])
    return owner, org["id"], brand_id, f"/api/v1/orgs/{org['id']}/brands/{brand_id}"


async def listed(c: AsyncClient, base: str, sub: str, **params: Any) -> list[dict[str, Any]]:
    r = await c.get(f"{base}/anomalies", params=params, headers=auth(sub))
    assert r.status_code == 200, r.text
    return list(r.json())


async def test_an_injected_spike_is_found_once_and_audited(
    client: AsyncClient,  # noqa: F811
    test_db: DbHandles,
) -> None:
    owner, org_id, brand_id, base = await setup(client)
    src = await source(client, base, owner, channel="organic")
    first = await upload(client, base, owner, src["id"], history())
    assert first.status_code == 201, first.text
    # The steady history raises nothing.
    assert await listed(client, base, owner) == []

    spike = await upload(client, base, owner, src["id"], [obs("sessions", 400, SPIKE)])
    assert spike.status_code == 201, spike.text
    [found] = await listed(client, base, owner)
    assert (found["kpi"], found["channel"], found["day"], found["direction"]) == (
        "sessions",
        "organic",
        str(SPIKE),
        "up",
    )
    assert found["value"]["value"] == "400"
    assert found["value"]["classification"] == "measured"
    assert found["expected_low"]["classification"] == "estimated"
    assert float(found["expected_high"]["value"]) < 400
    assert float(found["score"]) > 3.5
    assert (found["method"], found["status"], found["data_realm"]) == ("robust_z@1", "new", "live")
    assert found["evidence"] == "observational"
    assert found["baseline"]["mode"] == "trailing"
    assert "above the usual" in found["summary"]
    assert found["sync_run_id"] == spike.json()["id"]

    # Checking the same run again adds nothing: one alert per series and day.
    ctx = OrgContext(org_id=UUID(org_id), actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await session.get(DataSource, UUID(src["id"]))
        assert row is not None
        again = await anomalies.detect_for_run(session, ctx, row, UUID(spike.json()["id"]))
        assert again.detected == []
        assert [c.anomaly.id for c in again.checks if c.anomaly] == [UUID(found["id"])]
        audits = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id == UUID(found["id"]))
                .order_by(AuditEvent.id)
            )
        )
        events = list(
            await session.scalars(
                select(OutboxEvent.event_type).where(OutboxEvent.entity_id == UUID(found["id"]))
            )
        )
    assert audits == ["measurement.anomaly.detected"]
    assert events == ["measurement.anomaly.detected"]
    assert brand_id in base


async def test_missing_days_are_never_zero(client: AsyncClient) -> None:  # noqa: F811
    owner, _, _, base = await setup(client)
    src = await source(client, base, owner, channel="organic")
    # Every other day of the trailing four weeks is missing.
    skip = {SPIKE - timedelta(days=k) for k in range(1, 29) if k % 2}
    await upload(client, base, owner, src["id"], history(28, skip=skip))
    await upload(client, base, owner, src["id"], [obs("sessions", 100, SPIKE)])
    # 14 values: enough, and an ordinary day is ordinary (as zeros, the median would be 0).
    r = await client.get(
        f"{base}/anomalies/check",
        params={"kpi": "sessions", "channel": "organic", "day": str(SPIKE)},
        headers=auth(owner),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["status"], body["anomaly"], body["baseline_days"]) == ("ok", False, 14)
    assert await listed(client, base, owner) == []

    # A day without a value is unavailable, never a drop to zero.
    gap = SPIKE - timedelta(days=1)
    r = await client.get(
        f"{base}/anomalies/check",
        params={"kpi": "sessions", "channel": "organic", "day": str(gap)},
        headers=auth(owner),
    )
    assert (r.json()["status"], r.json()["anomaly"]) == ("unavailable", False)
    assert r.json()["reason"].startswith(f"no value for {gap}")

    # A withheld value is missing too.
    later = SPIKE + timedelta(days=1)
    await upload(
        client, base, owner, src["id"], [obs("sessions", None, later, value_status="withheld")]
    )
    r = await client.get(
        f"{base}/anomalies/check",
        params={"kpi": "sessions", "channel": "organic", "day": str(later)},
        headers=auth(owner),
    )
    assert r.json()["status"] == "unavailable"
    assert "missing input" in r.json()["reason"]

    # Thin history: a new channel with a week of data.
    other = await source(client, base, owner, name="New site", channel="blog")
    week = [obs("sessions", 100, SPIKE - timedelta(days=k)) for k in range(7, 0, -1)]
    await upload(client, base, owner, other["id"], [*week, obs("sessions", 900, SPIKE)])
    r = await client.get(
        f"{base}/anomalies/check",
        params={"kpi": "sessions", "channel": "blog", "day": str(SPIKE)},
        headers=auth(owner),
    )
    assert r.json()["status"] == "unavailable"
    assert r.json()["reason"].startswith("thin history: 7 of the 28 days")
    assert await listed(client, base, owner) == []


async def test_demo_anomalies_stay_in_the_demo_realm(client: AsyncClient) -> None:  # noqa: F811
    owner, _, _, base = await setup(client)
    live = await source(client, base, owner, channel="organic")
    demo = await source(client, base, owner, kind="simulated", name="Twin", channel="organic")
    await upload(client, base, owner, live["id"], [*history(), obs("sessions", 100, SPIKE)])
    await upload(client, base, owner, demo["id"], [*history(), obs("sessions", 5, SPIKE)])
    [found] = await listed(client, base, owner)
    assert (found["data_realm"], found["direction"]) == ("demo", "down")
    assert found["value"]["data_realm"] == "demo"
    assert await listed(client, base, owner, realm="live") == []
    live_check = await client.get(
        f"{base}/anomalies/check",
        params={"kpi": "sessions", "channel": "organic", "day": str(SPIKE)},
        headers=auth(owner),
    )
    assert (live_check.json()["status"], live_check.json()["anomaly"]) == ("ok", False)


async def test_acknowledge_and_dismiss(client: AsyncClient, test_db: DbHandles) -> None:  # noqa: F811
    owner, org_id, brand_id, base = await setup(client)
    src = await source(client, base, owner, channel="organic")
    await upload(client, base, owner, src["id"], history(45, end=SPIKE - timedelta(days=1)))
    await upload(
        client,
        base,
        owner,
        src["id"],
        [obs("sessions", 400, SPIKE - timedelta(days=1)), obs("sessions", 1, SPIKE)],
    )
    rows = await listed(client, base, owner, status="new")
    assert [r["day"] for r in rows] == [str(SPIKE), str(SPIKE - timedelta(days=1))]
    newest, older = rows

    viewer, _ = await add_member(test_db, UUID(org_id), await user_id_of(client, owner), "viewer")
    assert len(await listed(client, base, viewer)) == 2
    denied = await client.post(
        f"{base}/anomalies/{older['id']}/acknowledge", json={}, headers=auth(viewer)
    )
    assert denied.status_code == 403

    ack = await client.post(
        f"{base}/anomalies/{older['id']}/acknowledge",
        json={"note": "campaign launch"},
        headers=auth(owner),
    )
    assert ack.status_code == 200, ack.text
    owner_id = str(await user_id_of(client, owner))
    assert (ack.json()["status"], ack.json()["acted_by"]) == ("acknowledged", owner_id)
    assert ack.json()["acted_at"] is not None
    twice = await client.post(
        f"{base}/anomalies/{older['id']}/dismiss", json={"note": "nope"}, headers=auth(owner)
    )
    assert (twice.status_code, twice.json()["code"]) == (409, "already_acknowledged")

    no_reason = await client.post(
        f"{base}/anomalies/{newest['id']}/dismiss", json={}, headers=auth(owner)
    )
    assert no_reason.status_code == 422
    dismissed = await client.post(
        f"{base}/anomalies/{newest['id']}/dismiss",
        json={"note": "tracking outage"},
        headers=auth(owner),
    )
    assert (dismissed.status_code, dismissed.json()["status"]) == (200, "dismissed")
    assert await listed(client, base, owner, status="new") == []
    assert [r["status"] for r in await listed(client, base, owner)] == ["dismissed", "acknowledged"]

    ctx = OrgContext(org_id=UUID(org_id), actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        actions = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_type == "metric_anomaly")
                .order_by(AuditEvent.id)
            )
        )
    assert actions == [
        "measurement.anomaly.detected",
        "measurement.anomaly.detected",
        "measurement.anomaly.acknowledged",
        "measurement.anomaly.dismissed",
    ]
    assert brand_id in base


async def test_other_organizations_see_and_change_nothing(
    client: AsyncClient,  # noqa: F811
    test_db: DbHandles,
) -> None:
    owner, _, brand_id, base = await setup(client)
    src = await source(client, base, owner, channel="organic")
    await upload(client, base, owner, src["id"], [*history(), obs("sessions", 400, SPIKE)])
    [found] = await listed(client, base, owner)

    intruder, other_org, other_brand, other_base = await setup(client)
    # Their own brand lists nothing; ours is refused; acting on our anomaly finds nothing.
    assert await listed(client, other_base, intruder) == []
    assert (await client.get(f"{base}/anomalies", headers=auth(intruder))).status_code in (
        403,
        404,
    )
    for path in (f"{base}/anomalies/{found['id']}", f"{other_base}/anomalies/{found['id']}"):
        r = await client.post(
            f"{path}/acknowledge", json={"note": "not mine"}, headers=auth(intruder)
        )
        assert r.status_code in (403, 404), r.text
    check = await client.get(
        f"{other_base}/anomalies/check",
        params={"kpi": "sessions", "channel": "organic", "day": str(SPIKE)},
        headers=auth(intruder),
    )
    assert check.json()["status"] == "unavailable"

    # Row-level security: the other organization's session reads no row, even by id.
    ctx = OrgContext(org_id=UUID(other_org), actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert await session.get(MetricAnomaly, UUID(found["id"])) is None
        assert await anomalies.listed(session, UUID(brand_id)) == []
        with pytest.raises(Exception, match="anomaly"):
            await anomalies.get(session, UUID(other_brand), UUID(found["id"]))


async def test_a_failing_check_never_breaks_the_sync(
    client: AsyncClient,  # noqa: F811
    test_db: DbHandles,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, org_id, _, base = await setup(client)
    src = await source(client, base, owner, channel="organic")

    async def broken(
        session: AsyncSession, ctx: OrgContext, source: DataSource, run_id: UUID
    ) -> anomalies.AfterSync:
        # A write inside the check, then a failure: the savepoint takes back only this.
        await audit.record(session, ctx, "test.anomaly_check", "sync_run", run_id, {})
        raise RuntimeError("boom")

    monkeypatch.setattr(anomalies, "detect_for_run", broken)
    r = await upload(client, base, owner, src["id"], [*history(), obs("sessions", 400, SPIKE)])
    assert r.status_code == 201, r.text
    ctx = OrgContext(org_id=UUID(org_id), actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        stored = await session.scalar(
            select(MetricObservation.id).where(
                MetricObservation.sync_run_id == UUID(r.json()["id"])
            )
        )
        assert stored is not None
        assert (
            await session.scalar(
                select(AuditEvent.id).where(AuditEvent.action == "test.anomaly_check")
            )
            is None
        )
        synced = await session.scalar(
            select(AuditEvent.id).where(AuditEvent.action == "measurement.sync_run.ingested")
        )
        assert synced is not None
    assert await listed(client, base, owner) == []


async def test_a_connector_sync_checks_the_days_it_wrote(
    client: AsyncClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.test_connector_sync import connect, make_org, sync

    org = await make_org(client)
    account = await connect(client, org)
    seen: list[anomalies.AfterSync | None] = []
    original = anomalies.after_sync

    async def spy(
        session: AsyncSession, ctx: OrgContext, data_source_id: UUID, run_id: UUID
    ) -> anomalies.AfterSync | None:
        result = await original(session, ctx, data_source_id, run_id)
        seen.append(result)
        return result

    monkeypatch.setattr(anomalies, "after_sync", spy)
    r = await sync(client, org, account, "2026-10-01", "2026-11-29")
    assert r.status_code == 201, r.text
    [result] = seen
    assert result is not None
    # The newest two weeks were checked, each with eight weeks or more of history before.
    checked = {c.check.day for c in result.checks}
    assert min(checked) == date(2026, 11, 16)
    assert max(checked) == date(2026, 11, 29)
    assert all(c.realm == "demo" for c in result.checks)
    assert any(c.check.status == "ok" for c in result.checks)
    base = f"{org.base}/brands/{org.brand_id}"
    assert all(a["data_realm"] == "demo" for a in await listed(client, base, org.owner))
    # The same numbers again write nothing, so nothing is checked.
    again = await sync(client, org, account, "2026-10-01", "2026-11-29")
    assert again.status_code == 200
    assert len(seen) == 1
