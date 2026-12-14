"""Email numbers in measurement (backlog 6.5.6): the provider's daily counts per campaign
are stored as observations by the account's sync, and a campaign's delivery, bounce and
complaint rates are computed in code from the registry over their sums, each with the
observations and the stored provider responses it came from."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from mos.connectors.sdk import Account, SyncWindow
from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, team
from tests.test_email_campaigns import ask, campaign, contact, email_adaptation, twin, until_done
from tests.test_email_events import sync_events
from tests.test_publications import connect

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def numbers(t: Team, row: dict[str, Any], who: str = "viewer") -> dict[str, Any]:
    r = await t.call(who, "GET", f"/email-campaigns/{row['id']}/metrics")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def by_kpi(found: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {v["kpi"]: v for v in found["values"]}


async def test_a_campaign_s_rates_come_from_the_provider_s_counts(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    for name in ("asha", "ravi", "complain+meera", "lost+dev", "bounce+kai", "soft+zoya"):
        await contact(t, f"{name}@example.test")
    await contact(t, "fail+noor@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), account)

    # Nothing has gone yet: every rate says why it is unavailable.
    before = by_kpi(await numbers(t, row))
    assert set(before) == {
        "email_delivery_rate",
        "email_bounce_rate",
        "email_soft_bounce_rate",
        "email_complaint_rate",
    }
    assert {v["status"] for v in before.values()} == {"unavailable"}
    assert before["email_delivery_rate"]["reason"] == (
        "Numbers are read once the campaign's first batch goes."
    )

    assert (await ask(t, row)).status_code == 202
    assert await until_done(t, test_db, s3_store, row) == "sent"
    waiting = by_kpi(await numbers(t, row))
    assert waiting["email_bounce_rate"]["reason"] == (
        "The provider has not reported on this campaign yet."
    )

    r = await sync_events(t, account)
    assert r.status_code == 201, r.text
    found = await numbers(t, row)
    values = by_kpi(found)
    # 6 taken (the refused one never was), 4 delivered, 1 hard and 1 soft bounce, 1 complaint.
    delivery = values["email_delivery_rate"]
    assert (delivery["status"], delivery["value"], delivery["classification"]) == (
        "ok",
        "66.67",
        "calculated",
    )
    assert delivery["inputs"] == {"emails_delivered": "4", "emails_sent": "6"}
    assert values["email_bounce_rate"]["value"] == "16.67"
    assert values["email_soft_bounce_rate"]["value"] == "16.67"
    assert values["email_complaint_rate"]["value"] == "25.000"
    today = datetime.now(UTC).date().isoformat()
    for value in values.values():
        assert value["data_realm"] == "demo"
        assert value["period"] == [today, today]
        # The provider may still report late events for the last two days.
        assert value["provisional"] is True
    assert found["as_of"] == today
    metrics = {(o["metric_key"], o["value"]) for o in found["observations"]}
    assert {
        ("emails_sent", "6"),
        ("emails_delivered", "4"),
        ("emails_bounced", "1"),
        ("emails_complained", "1"),
    } <= metrics
    assert {o["entity_type"] for o in found["observations"]} == {"email_campaign"}
    assert {o["entity_id"] for o in found["observations"]} == {row["id"]}
    assert len(found["runs"]) == 1
    assert found["source"]["data_realm"] == "demo"

    # A second campaign's numbers are its own.
    other = await campaign(t, await email_adaptation(t, test_db), account)
    assert (await ask(t, other)).status_code == 202
    assert await until_done(t, test_db, s3_store, other) == "sent"
    assert (await sync_events(t, account)).status_code == 201
    mine = by_kpi(await numbers(t, row))
    assert mine["email_delivery_rate"]["inputs"] == {"emails_delivered": "4", "emails_sent": "6"}
    theirs = by_kpi(await numbers(t, other))
    # The bounced and complained addresses are suppressed now: 4 were sent, 3 delivered.
    assert theirs["email_delivery_rate"]["inputs"] == {"emails_delivered": "3", "emails_sent": "4"}


async def test_numbers_stay_in_their_organization(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    account = await connect(t, "simulated_email", f"news-{uuid4().hex[:8]}")
    await contact(t, "asha@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), account)
    other = await team(client, test_db)
    r = await client.get(
        f"{other.base}/email-campaigns/{row['id']}/metrics", headers=auth(other.subs["owner"])
    )
    assert r.status_code == 404


async def test_the_twin_counts_each_campaign_s_messages_per_day_from_its_payload(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    assert twin().profile.metrics == (
        "emails_sent",
        "emails_delivered",
        "emails_bounced",
        "emails_soft_bounced",
        "emails_complained",
    )
    assert twin().profile.settlement_days == 2
    ref = f"news-{uuid4().hex[:8]}"
    connected = await connect(t, "simulated_email", ref)
    for name in ("asha", "bounce+ravi"):
        await contact(t, f"{name}@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), connected)
    assert (await ask(t, row)).status_code == 202
    assert await until_done(t, test_db, s3_store, row) == "sent"
    assert {s.campaign_ref for s in twin().sent(ref)} == {row["id"]}

    account = Account(UUID(t.org), UUID(t.brand), ref, "demo")
    today = datetime.now(UTC).date()
    found = await twin().sync(account, "email_events", SyncWindow(today, today))
    counted = {(o.metric_key, o.value) for o in found.observations}
    assert counted == {
        ("emails_sent", 2),
        ("emails_delivered", 1),
        ("emails_bounced", 1),
        ("emails_soft_bounced", 0),
        ("emails_complained", 0),
    }
    assert {(o.entity_type, o.entity_id, o.grain) for o in found.observations} == {
        ("email_campaign", row["id"], "day")
    }
    assert all(o.period_start == o.period_end == today for o in found.observations)
    assert b"@" not in found.raw
    # A day with nothing reported has no rows.
    yesterday = today - timedelta(days=1)
    empty = await twin().sync(account, "email_events", SyncWindow(yesterday, yesterday))
    assert empty.observations == ()
