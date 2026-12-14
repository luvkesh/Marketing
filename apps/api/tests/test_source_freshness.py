"""Source freshness (backlog 2.6.7): a source with no successful sync inside its SLA is
stale, and every place a source is shown says so."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text

from mos.audit.models import AuditEvent
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.measurement.freshness import SourceFreshness, assess
from tests.conftest import DbHandles
from tests.helpers import auth
from tests.test_api_governance import Org
from tests.test_api_measurement import brand, calc, obs, source, upload  # noqa: F401
from tests.test_connector_sync import client, connect, org, sync  # noqa: F401

NOW = datetime(2026, 12, 13, 12, tzinfo=UTC)


def test_freshness_rule() -> None:
    hour = timedelta(hours=1)
    assert assess(None, 24, NOW) == SourceFreshness("never_synced", None)
    assert assess(None, None, NOW).status == "never_synced"
    assert assess(NOW - 100 * hour, None, NOW) == SourceFreshness("no_sla", NOW - 100 * hour)
    assert assess(NOW - 24 * hour, 24, NOW).status == "fresh"  # due exactly now: still fresh
    late = NOW - 25 * hour
    assert assess(late, 24, NOW) == SourceFreshness("stale", late, NOW - hour)


async def age(test_db: DbHandles, source_id: str, hours: int) -> None:
    """Moves a source's last sync into the past (only the database owner can)."""
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE data_source SET last_synced_at = last_synced_at"
                " - make_interval(hours => :h) WHERE id = :i"
            ),
            {"h": hours, "i": source_id},
        )


async def listed(api: AsyncClient, base: str, sub: str, source_id: str) -> dict[str, Any]:
    r = await api.get(f"{base}/measurement/sources", headers=auth(sub))
    assert r.status_code == 200, r.text
    return next(s for s in r.json() if s["id"] == source_id)


@pytest.mark.integration
async def test_uploads_keep_a_source_fresh_until_its_sla_passes(
    client: AsyncClient,  # noqa: F811
    test_db: DbHandles,
    brand: tuple[str, str, str],  # noqa: F811
    s3_store: S3ObjectStore,
) -> None:
    owner, _, base = brand
    src = await source(client, base, owner, freshness_sla_hours=24)
    assert (src["freshness"], src["last_synced_at"], src["stale_since"]) == (
        "never_synced",
        None,
        None,
    )
    first = await upload(client, base, owner, src["id"], [obs("sessions", 10)], key="freshness-1")
    assert first.status_code == 201, first.text
    fresh = await listed(client, base, owner, src["id"])
    assert fresh["freshness"] == "fresh"
    synced = datetime.fromisoformat(fresh["last_synced_at"])
    assert abs(datetime.now(UTC) - synced) < timedelta(minutes=1)

    await age(test_db, src["id"], 25)
    stale = await listed(client, base, owner, src["id"])
    assert stale["freshness"] == "stale"
    was = datetime.fromisoformat(stale["last_synced_at"])
    assert datetime.fromisoformat(stale["stale_since"]) == was + timedelta(hours=24)
    # A retried upload brings nothing newer, so the source stays stale.
    again = await upload(client, base, owner, src["id"], [obs("sessions", 10)], key="freshness-1")
    assert again.status_code == 200
    assert (await listed(client, base, owner, src["id"]))["freshness"] == "stale"

    # The inspector shows the same freshness for the sources behind a value.
    value = await calc(client, base, owner, kpi="sessions")
    explained = await client.get(
        f"{base}/measurement/calculations/{value['calculation_id']}/explain", headers=auth(owner)
    )
    assert [(s["id"], s["freshness"]) for s in explained.json()["sources"]] == [
        (src["id"], "stale")
    ]

    await upload(client, base, owner, src["id"], [obs("sessions", 12)], key="freshness-2")
    assert (await listed(client, base, owner, src["id"]))["freshness"] == "fresh"
    no_sla = await source(client, base, owner, name="Ad hoc export")
    await upload(client, base, owner, no_sla["id"], [obs("sessions", 1)])
    assert (await listed(client, base, owner, no_sla["id"]))["freshness"] == "no_sla"


@pytest.mark.integration
async def test_a_connector_sync_with_nothing_new_still_counts(
    client: AsyncClient,  # noqa: F811
    test_db: DbHandles,
    org: Org,  # noqa: F811
) -> None:
    account = await connect(client, org)
    base = f"{org.base}/brands/{org.brand_id}"
    source_id = str(account["data_source_id"])
    created = await listed(client, base, org.owner, source_id)
    # Connected sources take the connector's SLA.
    assert (created["freshness_sla_hours"], created["freshness"]) == (36, "never_synced")

    first = await sync(client, org, account, "2026-11-01", "2026-11-07")
    assert first.status_code == 201, first.text
    assert (await listed(client, base, org.owner, source_id))["freshness"] == "fresh"
    await age(test_db, source_id, 40)
    assert (await listed(client, base, org.owner, source_id))["freshness"] == "stale"

    same = await sync(client, org, account, "2026-11-01", "2026-11-07")
    assert (same.status_code, same.json()["created"]) == (200, False)
    assert (await listed(client, base, org.owner, source_id))["freshness"] == "fresh"
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        actions = await session.scalars(
            select(AuditEvent.action).where(
                AuditEvent.entity_id == UUID(same.json()["sync_run_id"])
            )
        )
        assert "measurement.sync_run.unchanged" in actions.all()
