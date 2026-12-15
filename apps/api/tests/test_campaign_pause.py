"""The emergency pause (backlog 7.8.1, P7 exit criterion 5): an activated pause refuses the
next action within five seconds at the Action Gateway and at the connector worker's check
before it runs; a pause that also pauses the platform's campaigns asks, as the pause, for
an ``ads.pause`` of every active campaign under it (allowed under the pause, once per pause
and campaign, verified by read); releasing the pause resumes nothing."""

import time
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.ads import pausing
from mos.audit.models import AuditEvent
from mos.connectors.sdk import Account
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.governance import service as governance
from mos.governance.models import ActionExecution, ActionRequest
from mos.integrations import service as integrations
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_ad_launch import (
    attempt,
    budget,
    drafted,
    launched,
    person,
    shown,
    system,
    twin,
)
from tests.test_calendar import Team, team
from tests.test_publications import connect
from tests.test_publish_engine import TOKENS

pytestmark = pytest.mark.integration

LIMIT_SECONDS = 5.0


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def activate(t: Team, **body: Any) -> dict[str, Any]:
    payload = {"scope_type": "org", "reason": "Spend runaway on the monsoon campaign", **body}
    r = await t.client.post(
        f"/api/v1/orgs/{t.org}/governance/pauses", json=payload, headers=auth(t.subs["owner"])
    )
    assert r.status_code in (200, 201), r.text
    out: dict[str, Any] = r.json()
    return out


async def running(
    t: Team,
    test_db: DbHandles,
    store: S3ObjectStore,
    platform: str = "simulated_meta_ads",
    **fields: Any,
) -> tuple[dict[str, Any], dict[str, Any]]:
    account, c = await drafted(t, test_db, platform, **fields)
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, store, c) == "active"
    return account, await shown(t, c)


async def reads(test_db: DbHandles, t: Team, account: dict[str, Any], platform: str) -> Any:
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await integrations.get_account(session, UUID(t.brand), UUID(account["id"]))
        acct: Account = integrations.account_for(row)
    return {c.ref: c.status for c in await twin(platform).campaigns(acct)}


async def round_of(t: Team, test_db: DbHandles, store: S3ObjectStore, pause_id: str) -> Any:
    async with tenant_session(system(t), test_db.app_maker) as session:
        return await pausing.run(session, system(t), store, TOKENS, UUID(pause_id))


async def test_a_pause_refuses_the_next_action_within_five_seconds_everywhere(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    account, queued = await drafted(t, test_db)
    _, refused = await drafted(t, test_db)
    # Allowed before the pause: its token would be issued after it.
    assert (await launched(t, queued)).json()["launch_state"] == "queued"

    started = time.monotonic()
    pause = await activate(t)
    # At the gateway: the next request is refused.
    back = (await launched(t, refused)).json()
    at_gateway = time.monotonic() - started
    assert back["status"] == "draft"
    assert "paused at org scope" in back["reason"]
    # At the worker's check before it runs: the decided launch does not run.
    assert await attempt(t, test_db, s3_store, queued) == "draft"
    at_worker = time.monotonic() - started
    assert "actions are paused at org scope" in (await shown(t, queued))["reason"]
    assert twin().made(account["account_ref"]) == 0
    assert at_gateway < LIMIT_SECONDS
    assert at_worker < LIMIT_SECONDS
    assert pause["pause_platform"] is False


async def test_a_pause_also_pauses_the_platform_s_campaigns_once_and_resumes_none(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db, limit_minor=100_000_000)
    meta, on_meta = await running(t, test_db, s3_store)
    google, on_google = await running(
        t, test_db, s3_store, "simulated_google_ads", objective="SEARCH"
    )

    # A channel pause covers the Meta campaign only.
    channel = await activate(t, scope_type="channel", scope_key="meta_ads", pause_platform=True)
    assert channel["pause_platform"] is True
    done = await round_of(t, test_db, s3_store, channel["id"])
    assert (done.paused, done.failed, done.pending) == (1, 0, 0)
    assert (await reads(test_db, t, meta, "simulated_meta_ads"))[
        on_meta["platform_ref"]
    ] == "paused"
    assert (await shown(t, on_meta))["status"] == "paused"
    assert (await shown(t, on_meta))["reason"].startswith("Paused with the channel pause")
    assert (await shown(t, on_google))["status"] == "active"
    async with tenant_session(system(t), test_db.app_maker) as session:
        [asked] = await session.scalars(
            select(ActionRequest).where(ActionRequest.action_type == "ads.pause")
        )
        assert (asked.requester_type, asked.requester_ref, asked.decision) == (
            "pause",
            channel["id"],
            "allow",
        )
        # Asked under the active pause that covers it, and allowed.
        assert asked.channel == "meta_ads"
    # Once per pause and campaign: another round asks nothing more.
    again = await round_of(t, test_db, s3_store, channel["id"])
    assert (again.paused, again.pending) == (0, 0)

    # Asked to also pause the platform's campaigns, an active org pause covers Google's.
    org = await activate(t)
    assert org["pause_platform"] is False
    org = await activate(t, pause_platform=True)
    assert org["pause_platform"] is True
    done = await round_of(t, test_db, s3_store, org["id"])
    assert (done.paused, done.failed, done.pending) == (1, 0, 0)
    assert (await reads(test_db, t, google, "simulated_google_ads"))[
        on_google["platform_ref"]
    ] == "paused"
    async with tenant_session(system(t), test_db.app_maker) as session:
        kinds = list(
            await session.scalars(
                select(OutboxEvent.event_type)
                .where(OutboxEvent.entity_id == UUID(org["id"]))
                .order_by(OutboxEvent.occurred_at, OutboxEvent.id)
            )
        )
        assert kinds == ["governance.pause.activated", "governance.pause.platform_requested"]
        paused = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id == UUID(on_google["id"]))
                .order_by(AuditEvent.seq)
            )
        )
        assert paused[-1] == "ads.campaign.paused"

    # Releasing the pauses resumes nothing.
    owner = await person(t)
    async with tenant_session(owner, test_db.app_maker) as session:
        for pause_id in (channel["id"], org["id"]):
            await governance.release(session, owner, UUID(pause_id), "Fixed")
    assert (await reads(test_db, t, meta, "simulated_meta_ads"))[
        on_meta["platform_ref"]
    ] == "paused"
    assert (await reads(test_db, t, google, "simulated_google_ads"))[
        on_google["platform_ref"]
    ] == "paused"
    assert (await shown(t, on_google))["status"] == "paused"
    # A released pause asks for nothing.
    after = await round_of(t, test_db, s3_store, org["id"])
    assert (after.paused, after.failed, after.pending) == (0, 0, 0)


async def test_a_pause_that_cannot_pause_a_campaign_says_so_once(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    account, c = await running(t, test_db, s3_store)
    # Its ad account's sign-in expires after the launch; another Meta account is connected,
    # so the gateway allows the pause and the worker cannot run it.
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await integrations.get_account(session, UUID(t.brand), UUID(account["id"]))
        row.status = "expired"
    await connect(t, "simulated_meta_ads", f"ads-{uuid7()}")
    pause = await activate(t, pause_platform=True)
    done = await round_of(t, test_db, s3_store, pause["id"])
    assert (done.paused, done.failed, done.pending) == (0, 1, 0)
    after = await shown(t, c)
    assert after["status"] == "active"
    assert after["reason"].startswith("The org pause could not pause it")
    again = await round_of(t, test_db, s3_store, pause["id"])
    assert (again.failed, again.pending) == (1, 0)
    async with tenant_session(system(t), test_db.app_maker) as session:
        failures = list(
            await session.scalars(
                select(AuditEvent.action).where(
                    AuditEvent.entity_id == UUID(c["id"]),
                    AuditEvent.action == "ads.campaign.pause_failed",
                )
            )
        )
        [(asked, ran)] = await session.execute(
            select(ActionRequest, ActionExecution)
            .join(ActionExecution, ActionExecution.action_request_id == ActionRequest.id)
            .where(ActionRequest.action_type == "ads.pause")
        )
    assert len(failures) == 1
    assert (asked.decision, ran.status) == ("allow", "failed")


async def test_only_people_who_may_pause_ask_for_it(
    t: Team, client: AsyncClient, test_db: DbHandles
) -> None:
    body = {"scope_type": "org", "reason": "Stop", "pause_platform": True}
    for who in ("marketer", "viewer"):
        r = await client.post(
            f"/api/v1/orgs/{t.org}/governance/pauses", json=body, headers=auth(t.subs[who])
        )
        assert r.status_code == 403, r.text
