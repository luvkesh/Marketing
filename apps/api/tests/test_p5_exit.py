"""The Phase 5 exit criteria (DEVELOPMENT_ROADMAP.md, backlog 5.7.1), on the simulated
platforms, end to end through the outbox relay, Temporal and the connector worker:

1. approved adaptations are published to three platforms, each verified with the
   platform's id and link;
2. duplicates (a replayed request, an event delivered again, a lost answer) yield one post;
3. an expired sign-in holds the publication with the reason and marks the account
   expired, which the brand's home lists;
4. a format the platform cannot publish by API goes to a person (assisted mode), who
   records the post's link;
5. a post's numbers are shown with provenance: they trace to the stored platform
   response, and a number the platform does not report is unavailable, not zero.
"""

import asyncio
import hashlib
import json
import os
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.connectors import registry
from mos.connectors.simulated.publishing import POST_METRICS, SimulatedPublisher
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.measurement.models import SyncRun
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import PublishReport, PublishRequest
from mos.orchestration.workflows import PublishWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_outbox_relay import drain
from tests.test_publications import approved_adaptation, connect
from tests.test_publish_workflow import workers

pytestmark = pytest.mark.temporal


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


def twin(channel: str) -> SimulatedPublisher:
    return cast("SimulatedPublisher", registry.get(f"simulated_{channel}"))


async def schedule(
    t: Team, adaptation: dict[str, Any], account: dict[str, Any], key: str, seconds: float = 3
) -> dict[str, Any]:
    body = {
        "adaptation_id": adaptation["id"],
        "integration_account_id": account["id"],
        "scheduled_at": (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat(),
        "idempotency_key": key,
    }
    return await t.made("marketer", "POST", "/publications", body)


async def result(temporal_client: Client, t: Team, pub: dict[str, Any]) -> PublishReport:
    request = PublishRequest(org_id=UUID(t.org), publication_id=UUID(pub["id"]))
    handle = temporal_client.get_workflow_handle_for(PublishWorkflow.run, request.workflow_id)
    report: PublishReport = await asyncio.wait_for(handle.result(), timeout=90)
    return report


async def test_p5_exit(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    await drain(relay_maker)
    run = uuid4().hex[:8]
    text_only: dict[str, Any] = {"copy": {"text": "Cool hills"}, "asset_version_ids": []}
    instagram_post = await approved_adaptation(t, test_db)
    linkedin_post = await approved_adaptation(t, test_db, channel="linkedin", **text_only)
    x_post = await approved_adaptation(t, test_db, channel="x", **text_only)
    article = await approved_adaptation(
        t, test_db, channel="linkedin", format="article", **text_only
    )
    expiring_post = await approved_adaptation(t, test_db)

    ig = await connect(t, "simulated_instagram", f"ig-{run}")
    li = await connect(t, "simulated_linkedin", f"li-{run}")
    # Every send to this X account loses its answer after the post is made.
    x = await connect(t, "simulated_x", f"x-{run}:unknown")
    expiring = await connect(t, "simulated_instagram", f"ig2-{run}:auth_expired")

    key = f"pub-{uuid4()}"
    pubs = {
        "instagram": await schedule(t, instagram_post, ig, key),
        "linkedin": await schedule(t, linkedin_post, li, f"pub-{uuid4()}"),
        "x": await schedule(t, x_post, x, f"pub-{uuid4()}"),
    }
    held = await schedule(t, expiring_post, expiring, f"pub-{uuid4()}")
    # A double click or a retried request: the same publication, not a second one.
    replay = await t.call(
        "marketer",
        "POST",
        "/publications",
        {
            "adaptation_id": instagram_post["id"],
            "integration_account_id": ig["id"],
            "scheduled_at": pubs["instagram"]["scheduled_at"],
            "idempotency_key": key,
        },
    )
    assert (replay.status_code, replay.json()["id"]) == (200, pubs["instagram"]["id"])

    # (4) LinkedIn cannot publish articles by API: a person posts it and gives the link.
    assisted = await schedule(t, article, li, f"pub-{uuid4()}")
    assert (assisted["mode"], assisted["status"]) == ("assisted", "awaiting_person")
    assert assisted["mode_reason"] == (
        "LinkedIn's API cannot publish long-form articles; a person posts it."
    )
    link = {"url": f"https://www.linkedin.com/pulse/hills-{run}"}
    posted = await t.made("marketer", "POST", f"/publications/{assisted['id']}/posted", link)
    assert (posted["status"], posted["url"], posted["verified_at"]) == (
        "posted_by_person",
        link["url"],
        None,
    )

    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    orchestration, connectors = workers(temporal_client, settings, test_db, s3_store)
    try:
        async with orchestration, connectors:
            assert await relay_batch(relay_maker, relay.deliver) >= 4
            # The events delivered again start nothing new.
            reports = {c: await result(temporal_client, t, p) for c, p in pubs.items()}
            held_report = await result(temporal_client, t, held)
    finally:
        await redis.delete(stream_key(UUID(t.org)))
        await redis.aclose()

    # (1) Three platforms, each post verified with the platform's id and link.
    for channel, pub in pubs.items():
        assert reports[channel].status == "published", channel
        row = await t.made("viewer", "GET", f"/publications/{pub['id']}", None)
        account_ref = {"instagram": f"ig-{run}", "linkedin": f"li-{run}", "x": f"x-{run}:unknown"}
        (post,) = twin(channel).posts(account_ref[channel], pub["id"])
        assert row["status"] == "published"
        assert row["external_id"] == post
        assert row["url"] == f"https://simulated.invalid/{channel}/{post}"
        assert row["verified_at"] is not None
    # (2) The X answer was lost: the engine read the account, found the post, and did not
    # send it again.
    assert twin("x").sent(f"x-{run}:unknown", pubs["x"]["id"]) == 1
    assert twin("instagram").sent(f"ig-{run}", pubs["instagram"]["id"]) == 1

    # (3) The expired sign-in holds it with the reason, and the account shows expired.
    assert held_report.status == "held"
    held_row = await t.made("viewer", "GET", f"/publications/{held['id']}", None)
    # Found by the send itself, or first by the account's sync that the connection started.
    assert re.fullmatch(
        rf"The ig2-{run}:auth_expired (sign-in expired|account is expired): reconnect it, "
        r"then reschedule\.",
        held_row["reason"],
    ), held_row["reason"]
    accounts: list[dict[str, Any]] = (await t.call("viewer", "GET", "/integrations")).json()
    assert next(a for a in accounts if a["id"] == expiring["id"])["status"] == "expired"
    assert twin("instagram").posts(f"ig2-{run}:auth_expired") == []

    # (5) The Instagram post's numbers, read from the platform, trace to its response.
    today = datetime.now(UTC).date()
    window = {"resource": POST_METRICS, "window_start": str(today), "window_end": str(today)}
    await t.made("owner", "POST", f"/integrations/{ig['id']}/sync", window)
    metrics = await t.made(
        "viewer", "GET", f"/publications/{pubs['instagram']['id']}/metrics", None
    )
    values = {v["kpi"]: v for v in metrics["values"]}
    assert (values["impressions"]["status"], values["impressions"]["classification"]) == (
        "ok",
        "measured",
    )
    assert values["ctr"]["reason"] == "The platform does not report clicks for a post."
    (run_out,) = metrics["runs"]
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        stored = await session.scalar(select(SyncRun).where(SyncRun.id == UUID(run_out["id"])))
        assert stored is not None
        assert stored.raw_storage_key is not None
        raw = await s3_store.read(stored.raw_storage_key, 1_000_000)
    assert hashlib.sha256(raw).hexdigest() == run_out["raw_sha256"]
    numbers = {p["id"]: p["metrics"] for p in json.loads(raw)["posts"]}
    post_id = pubs_external(metrics)
    assert str(numbers[post_id]["impressions"]) == values["impressions"]["value"]


def pubs_external(metrics: dict[str, Any]) -> str:
    refs = {str(o["entity_id"]) for o in metrics["observations"]}
    assert len(refs) == 1
    return refs.pop()
