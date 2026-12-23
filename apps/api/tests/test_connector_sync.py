"""Connected account → sync → measurement → KPI with provenance down to the raw payload
(backlog 2.6.1 with connectors, P2 exit criteria 4 and 6 for simulated data)."""

import hashlib
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient

from mos.connectors import simulated
from mos.connectors.sdk import Account, ObservationDraft, SyncResult, SyncWindow
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of
from tests.test_api_governance import Org

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def make_org(client: AsyncClient) -> Org:
    owner = new_sub()
    created = await new_org(client, owner)
    brand = await first_brand(client, owner, created["id"])
    return Org(owner, UUID(created["id"]), UUID(brand), await user_id_of(client, owner))


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


async def connect(client: AsyncClient, org: Org, suffix: str = "") -> dict[str, Any]:
    # Unique per run: rate-limit state in Redis outlives a test run.
    r = await client.post(
        f"{org.base}/brands/{org.brand_id}/integrations",
        json={
            "platform": "simulated_social",
            "account_ref": f"page-{uuid7()}{suffix}",
            "display_name": "Demo page",
        },
        headers=auth(org.owner),
    )
    assert r.status_code == 201, r.text
    return dict(r.json())


async def sync(
    client: AsyncClient,
    org: Org,
    account: dict[str, Any],
    start: str,
    end: str,
    sub: str | None = None,
    resource: str = "daily_metrics",
) -> Any:
    return await client.post(
        f"{org.base}/brands/{org.brand_id}/integrations/{account['id']}/sync",
        json={"resource": resource, "window_start": start, "window_end": end},
        headers=auth(sub or org.owner),
    )


async def calc(client: AsyncClient, org: Org, kpi: str, realm: str = "demo", **body: Any) -> Any:
    r = await client.post(
        f"{org.base}/brands/{org.brand_id}/measurement/calculations",
        json={
            "kpi": kpi,
            "period_start": "2026-11-01",
            "period_end": "2026-11-30",
            "realm": realm,
            **body,
        },
        headers=auth(org.owner),
    )
    assert r.status_code == 201, r.text
    return r.json()


async def test_sync_into_measurement_and_trace_a_kpi_to_the_raw_payload(
    client: AsyncClient, org: Org, s3_store: S3ObjectStore
) -> None:
    account = await connect(client, org)
    r = await sync(client, org, account, "2026-11-01", "2026-11-30")
    assert r.status_code == 201, r.text
    run = r.json()
    assert (run["created"], run["written"], run["unchanged"]) == (True, 240, 0)
    assert run["data_source_id"] == account["data_source_id"]

    ctr = await calc(client, org, "ctr")
    assert (ctr["status"], ctr["data_realm"], ctr["classification"]) == ("ok", "demo", "calculated")
    explained = (
        await client.get(
            f"{org.base}/brands/{org.brand_id}/measurement/calculations/"
            f"{ctr['calculation_id']}/explain",
            headers=auth(org.owner),
        )
    ).json()
    assert len(explained["observations"]) == 60  # clicks and impressions for 30 days
    (stored_run,) = explained["runs"]
    assert stored_run["id"] == run["sync_run_id"]
    org_id, brand_id = str(org.org_id), str(org.brand_id)
    raw = await s3_store.read(
        f"org/{org_id}/brand/{brand_id}/raw/{account['data_source_id']}/{run['sync_run_id']}.json",
        1_000_000,
    )
    assert hashlib.sha256(raw).hexdigest() == stored_run["raw_sha256"] == run["raw_sha256"]

    # Simulated numbers never reach live aggregates.
    live = await calc(client, org, "ctr", realm="live")
    assert (live["status"], live["reason"]) == ("unavailable", "no data for this scope and period")


async def test_resyncing_never_double_counts(client: AsyncClient, org: Org) -> None:
    account = await connect(client, org)
    await sync(client, org, account, "2026-11-01", "2026-11-30")
    before = await calc(client, org, "sessions")

    same = await sync(client, org, account, "2026-11-01", "2026-11-30")
    assert (same.status_code, same.json()["created"], same.json()["written"]) == (200, False, 0)
    overlap = (await sync(client, org, account, "2026-11-15", "2026-12-05")).json()
    # 16 November days come back unchanged; 5 December days are new.
    assert (overlap["created"], overlap["written"], overlap["unchanged"]) == (True, 40, 128)
    after = await calc(client, org, "sessions")
    assert after["value"] == before["value"]
    assert after["status"] == "ok"


async def test_changed_numbers_supersede_and_history_is_kept(
    client: AsyncClient, org: Org, monkeypatch: pytest.MonkeyPatch
) -> None:
    account = await connect(client, org)
    await sync(client, org, account, "2026-11-01", "2026-11-05")
    before = await calc(client, org, "impressions", period_end="2026-11-05")
    original = simulated._day_metrics

    def revised(account_ref: str, day: str) -> dict[str, int | None]:
        metrics = original(account_ref, day)
        if day == "2026-11-03":
            impressions = metrics["impressions"]
            assert impressions is not None
            metrics["impressions"] = impressions + 1_000
        return metrics

    monkeypatch.setattr(simulated, "_day_metrics", revised)
    r = (await sync(client, org, account, "2026-11-01", "2026-11-05")).json()
    assert (r["written"], r["unchanged"]) == (1, 39)
    after = await calc(client, org, "impressions", period_end="2026-11-05")
    assert int(after["value"]) == int(before["value"]) + 1_000
    runs = await client.get(
        f"{org.base}/brands/{org.brand_id}/measurement/sources/{account['data_source_id']}/sync-runs",
        headers=auth(org.owner),
    )
    latest, first = runs.json()
    rows = await client.get(
        f"{org.base}/brands/{org.brand_id}/measurement/sources/{account['data_source_id']}"
        f"/sync-runs/{latest['id']}/observations",
        headers=auth(org.owner),
    )
    (correction,) = rows.json()
    assert correction["supersedes_id"] is not None
    assert first["records"] == 40


async def test_expired_credentials_are_kept_and_seen_by_the_gateway(
    client: AsyncClient, org: Org
) -> None:
    account = await connect(client, org, suffix=":auth_expired")
    r = await sync(client, org, account, "2026-11-01", "2026-11-02")
    assert (r.status_code, r.json()["code"]) == (409, "integration_expired")
    listed = await client.get(
        f"{org.base}/brands/{org.brand_id}/integrations", headers=auth(org.owner)
    )
    assert listed.json()[0]["status"] == "expired"
    again = await sync(client, org, account, "2026-11-01", "2026-11-02")
    assert again.json()["code"] == "integration_not_connected"


async def test_platform_rate_limits_are_honoured(client: AsyncClient, org: Org) -> None:
    account = await connect(client, org, suffix=":rate_limited")
    r = await sync(client, org, account, "2026-11-01", "2026-11-02")
    assert (r.status_code, r.json()["detail"]["retry_after_seconds"]) == (429, 30)
    # The account is now blocked in the shared limiter: no call reaches the platform.
    blocked = await sync(client, org, account, "2026-11-01", "2026-11-02")
    assert blocked.status_code == 429
    assert 25 < blocked.json()["detail"]["retry_after_seconds"] <= 30


async def test_sync_refusals(client: AsyncClient, test_db: DbHandles, org: Org) -> None:
    account = await connect(client, org)
    assert (await sync(client, org, account, "2026-11-01", "2026-11-02", resource="posts")).json()[
        "code"
    ] == "unknown_resource"
    backwards = await sync(client, org, account, "2026-11-02", "2026-11-01")
    assert backwards.status_code == 422
    too_long = await sync(client, org, account, "2025-01-01", "2026-11-01")
    assert too_long.json()["code"] == "sync_refused"
    for role, status in (("marketer", 403), ("analyst", 201)):
        member, _ = await add_member(test_db, org.org_id, org.owner_id, role)
        assert (
            await sync(client, org, account, "2026-11-01", "2026-11-01", member)
        ).status_code == status
    await client.post(
        f"{org.base}/brands/{org.brand_id}/integrations/{account['id']}/revoke",
        json={},
        headers=auth(org.owner),
    )
    revoked = await sync(client, org, account, "2026-11-01", "2026-11-02")
    assert revoked.json()["code"] == "integration_not_connected"


async def test_invalid_connector_output_stores_nothing(
    client: AsyncClient, org: Org, monkeypatch: pytest.MonkeyPatch
) -> None:
    account = await connect(client, org)

    async def outside(
        self: simulated.SimulatedSocial, a: Account, resource: str, w: SyncWindow
    ) -> SyncResult:
        draft = ObservationDraft(
            "sessions",
            w.end.replace(year=w.end.year + 1),
            w.end.replace(year=w.end.year + 1),
            "day",
            5,
        )
        return SyncResult(b"{}", "application/json", (draft,))

    monkeypatch.setattr(simulated.SimulatedSocial, "sync", outside)
    r = await sync(client, org, account, "2026-11-01", "2026-11-02")
    assert (r.status_code, r.json()["code"]) == (502, "connector_output_invalid")
    runs = await client.get(
        f"{org.base}/brands/{org.brand_id}/measurement/sources/{account['data_source_id']}/sync-runs",
        headers=auth(org.owner),
    )
    assert runs.json() == []


async def test_other_organizations_cannot_sync(client: AsyncClient, org: Org) -> None:
    account = await connect(client, org)
    stranger = await make_org(client)
    r = await client.post(
        f"{stranger.base}/brands/{stranger.brand_id}/integrations/{account['id']}/sync",
        json={
            "resource": "daily_metrics",
            "window_start": "2026-11-01",
            "window_end": "2026-11-01",
        },
        headers=auth(stranger.owner),
    )
    assert r.status_code == 404
