"""A published post's numbers (backlog 5.5.1, P5 exit criterion 5): read from the platform
into measurement by post, computed from the KPI registry in code, traced to the stored
platform response, and unavailable with a reason when missing: never zero."""

import hashlib
import json
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.connectors.sdk import Account, SyncWindow
from mos.connectors.simulated.publishing import POST_METRICS, SimulatedPublisher
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.measurement.models import SyncRun
from tests.conftest import DbHandles
from tests.connector_conformance import approved
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_publications import approved_adaptation, schedule
from tests.test_publish_engine import attempt, scheduled

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def by_kpi(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {v["kpi"]: v for v in body["values"]}


async def test_a_posts_numbers_trace_to_the_platform_response(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await scheduled(t, test_db, ref)
    metrics = f"/publications/{pub['id']}/metrics"

    # Scheduled, not published: nothing to read yet.
    before = await t.made("viewer", "GET", metrics, None)
    assert before["as_of"] is None
    assert {v["status"] for v in before["values"]} == {"unavailable"}
    assert by_kpi(before)["impressions"]["reason"] == (
        "Numbers are read once the post is published and verified."
    )

    assert (await attempt(t, test_db, s3_store, pub)).status == "published"
    unread = await t.made("viewer", "GET", metrics, None)
    assert by_kpi(unread)["impressions"]["reason"] == "No numbers have been read for this post yet."
    assert unread["source"]["data_realm"] == "demo"

    today = datetime.now(UTC).date()
    account = pub["integration_account_id"]
    window = {"resource": POST_METRICS, "window_start": str(today), "window_end": str(today)}
    synced = await t.made("owner", "POST", f"/integrations/{account}/sync", window)
    assert synced["written"] >= 2

    body = await t.made("viewer", "GET", metrics, None)
    values = by_kpi(body)
    assert body["as_of"] == str(today)
    impressions = values["impressions"]
    assert (impressions["status"], impressions["classification"]) == ("ok", "measured")
    assert impressions["data_realm"] == "demo"
    assert values["er_impressions"]["classification"] == "calculated"
    # Instagram reports no link clicks for a post: the click-through rate is unavailable,
    # not zero.
    ctr = values["ctr"]
    assert (ctr["status"], ctr["value"]) == ("unavailable", None)
    assert ctr["reason"] == "The platform does not report clicks for a post."
    # Reach may be withheld on a given day; then its rate says so instead of a number.
    reach = next(o for o in body["observations"] if o["metric_key"] == "reach")
    if reach["value_status"] == "withheld":
        assert values["er_reach"]["status"] == "unavailable"
    else:
        assert values["er_reach"]["status"] == "ok"

    # Every number traces to the stored response the platform sent.
    (run,) = body["runs"]
    assert run["id"] == synced["sync_run_id"]
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        stored = await session.scalar(select(SyncRun).where(SyncRun.id == UUID(run["id"])))
        assert stored is not None
        assert stored.raw_storage_key is not None
        raw = await s3_store.read(stored.raw_storage_key, 1_000_000)
    assert hashlib.sha256(raw).hexdigest() == run["raw_sha256"]
    (post,) = [p for p in json.loads(raw)["posts"] if p["id"] == pub_ref(body)]
    assert str(post["metrics"]["impressions"]) == impressions["value"]
    assert {o["sync_run_id"] for o in body["observations"]} == {run["id"]}

    # The same numbers read again change nothing.
    again = await t.call("owner", "POST", f"/integrations/{account}/sync", window)
    assert (again.status_code, again.json()["created"]) == (200, False)


def pub_ref(body: dict[str, Any]) -> str:
    refs = {str(o["entity_id"]) for o in body["observations"]}
    assert len(refs) == 1
    return refs.pop()


async def test_posts_a_person_made_and_other_organizations(
    t: Team, test_db: DbHandles, client: AsyncClient
) -> None:
    a = await approved_adaptation(t, test_db)
    by_hand = (await schedule(t, a, None)).json()
    link = {"url": "https://www.instagram.com/p/Cabc123/"}
    await t.made("marketer", "POST", f"/publications/{by_hand['id']}/posted", link)
    body = await t.made("viewer", "GET", f"/publications/{by_hand['id']}/metrics", None)
    assert by_kpi(body)["impressions"]["reason"] == (
        "A person posted it, so no connected account reads its numbers."
    )
    assert body["source"] is None

    other = await team(client, test_db)
    r = await other.call("viewer", "GET", f"/publications/{by_hand['id']}/metrics")
    assert r.status_code == 404


async def test_twins_report_lifetime_numbers_by_post() -> None:
    twin = SimulatedPublisher("instagram")
    account = Account(uuid4(), uuid4(), "ig-twin", "demo")
    sent = await twin.execute(
        account, approved("content.publish", "k-1", format="post", copy={"text": "Hills"})
    )
    assert sent.platform_ref is not None
    today = datetime.now(UTC).date()

    def read(as_of: date) -> dict[str, Any]:
        return {o.metric_key: o for o in observations[as_of]}

    observations = {}
    for days in range(200):
        as_of = today + timedelta(days=days)
        result = await twin.sync(account, POST_METRICS, SyncWindow(today, as_of))
        observations[as_of] = result.observations
        for o in result.observations:
            assert (o.entity_type, o.entity_id, o.grain) == ("post", sent.platform_ref, "lifetime")
            assert (o.period_start, o.period_end) == (today, as_of)
    first, later = read(today), read(today + timedelta(days=10))
    # Instagram reports no clicks; the audience grows with the post's age, then settles.
    assert "clicks" not in first
    first_value, later_value = first["impressions"].value, later["impressions"].value
    assert first_value is not None
    assert later_value is not None
    assert later_value > first_value
    # Some days the platform withholds reach: stored as withheld, with no value.
    withheld = [r["reach"] for r in map(read, observations) if r["reach"].value is None]
    assert withheld
    assert all(o.value_status == "withheld" for o in withheld)
    # A window that ends before the post was made reports nothing.
    none = await twin.sync(
        account, POST_METRICS, SyncWindow(today - timedelta(days=3), today - timedelta(days=1))
    )
    assert none.observations == ()
