"""Live updates for the workflows pages (backlog 2.2.6): server-sent events read from the
organization's event stream, filtered to the brand (and run), resumable with Last-Event-ID."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select, text

from mos.api import sse
from mos.api.workflow_routes import live_update
from mos.core.config import Settings, get_settings
from mos.core.db import tenant_session
from mos.outbox import stream
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org
from tests.test_workflow_runs import new_run, runs_url, three_task_graph

BRAND, RUN, TASK = uuid4(), uuid4(), uuid4()


def event(kind: str, **fields: Any) -> dict[str, Any]:
    return {
        "eventType": kind,
        "brandId": str(BRAND),
        "entity": fields.pop("entity", "task"),
        "entityId": str(fields.pop("entity_id", TASK)),
        "data": fields,
    }


# --- pure parts ----------------------------------------------------------------------------


def test_frames_are_single_line_json_with_the_stream_id() -> None:
    assert sse.frame("change", {"b": 1, "a": "x\ny"}, "1-0") == (
        'id: 1-0\nevent: change\ndata: {"a":"x\\ny","b":1}\n\n'
    )
    assert sse.frame("change", {}) == "event: change\ndata: {}\n\n"
    with pytest.raises(ValueError, match="single lines"):
        sse.frame("change", {}, "1-0\ndata: injected")


def test_only_this_brands_workflow_task_and_agent_events_pass() -> None:
    moved = event("task.state_changed", workflow_instance_id=str(RUN), to="planned")
    assert live_update(moved, BRAND, None) == {
        "type": "task.state_changed",
        "run": str(RUN),
        "entity": "task",
        "entity_id": str(TASK),
        "state": "planned",
    }
    assert live_update(moved, BRAND, RUN) is not None
    assert live_update(moved, BRAND, uuid4()) is None
    assert live_update(moved, uuid4(), None) is None
    run = event("workflow.state_changed", entity="workflow_instance", entity_id=RUN, to="paused")
    assert live_update(run, BRAND, RUN) == {
        "type": "workflow.state_changed",
        "run": str(RUN),
        "entity": "workflow_instance",
        "entity_id": str(RUN),
        "state": "paused",
    }
    agent = event(
        "agent.execution_finished",
        entity="agent_execution",
        workflow_instance_id=str(RUN),
        status="succeeded",
        cost_nanos=5,
    )
    found = live_update(agent, BRAND, RUN)
    assert found is not None
    assert (found["state"], "cost_nanos" in found) == ("succeeded", False)
    # Anything else, malformed or not, is left out.
    assert live_update(event("governance.approval.decided"), BRAND, None) is None
    assert live_update({"eventType": 3}, BRAND, None) is None
    assert live_update({**moved, "data": "x"}, BRAND, RUN) is None


# --- the endpoint --------------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    settings = Settings(environment="ci", events_stream_seconds=1, events_heartbeat_seconds=1)
    async for c in make_client(test_db, settings=settings):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


@pytest.fixture
async def redis(org: Org) -> AsyncIterator[Redis]:
    r = Redis.from_url(str(get_settings().redis_url))
    yield r
    await r.delete(stream.stream_key(org.org_id))
    await r.aclose()


async def relay(test_db: DbHandles, org: Org, redis: Redis) -> None:
    """Appends the organization's outbox events to its stream, as the relay does."""
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        events = list(await session.scalars(select(OutboxEvent).order_by(OutboxEvent.id)))
    await redis.delete(stream.stream_key(org.org_id))
    for e in events:
        await stream.publish(redis, e, maxlen=1000)


def changes(body: str) -> list[tuple[str, dict[str, Any]]]:
    """(id, data) of each `change` event in a stream body."""
    found = []
    for block in body.split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if fields.get("event") == "change":
            found.append((fields["id"], json.loads(fields["data"])))
    return found


async def listen(
    client: AsyncClient, org: Org, *, after: str | None = None, **query: str
) -> tuple[int, str]:
    headers = auth(org.owner) | ({"Last-Event-ID": after} if after else {})
    r = await client.get(f"{runs_url(org)}/events", params=query, headers=headers)
    return r.status_code, r.text


@pytest.mark.integration
async def test_a_reconnecting_browser_gets_this_brands_run_events_in_order(
    client: AsyncClient, test_db: DbHandles, org: Org, redis: Redis
) -> None:
    run_id = await new_run(test_db, org)
    await three_task_graph(test_db, org, run_id)
    paused = await client.post(
        f"{runs_url(org)}/{run_id}/pause", json={"reason": "Hold it"}, headers=auth(org.owner)
    )
    assert paused.status_code == 200, paused.text
    other_run = await new_run(test_db, org, key="content.other")
    created = await client.post(
        f"{org.base}/brands", json={"name": "Second"}, headers=auth(org.owner)
    )
    second = UUID(created.json()["id"])
    await new_run(test_db, org, key="content.second", brand_id=second)
    await relay(test_db, org, redis)

    status, body = await listen(client, org, after="0-0")
    assert status == 200
    assert body.startswith("retry: 3000\n\n")
    everything = changes(body)
    assert [(c["type"], c["state"]) for _, c in everything] == [
        ("workflow.created", "draft"),
        ("task.created", "draft"),
        ("task.created", "draft"),
        ("task.created", "draft"),
        ("task.state_changed", "planned"),
        ("workflow.state_changed", "paused"),
        ("workflow.created", "draft"),
    ]
    assert {c["run"] for _, c in everything} == {str(run_id), str(other_run)}
    ids = [i for i, _ in everything]
    assert ids == sorted(ids, key=lambda i: tuple(int(p) for p in i.split("-")))

    # One run only, and resuming after an id skips what came before it.
    _, body = await listen(client, org, after="0-0", run_id=str(run_id))
    one = changes(body)
    assert len(one) == 6
    assert {c["run"] for _, c in one} == {str(run_id)}
    _, body = await listen(client, org, after=one[3][0], run_id=str(run_id))
    assert [c["type"] for _, c in changes(body)] == ["task.state_changed", "workflow.state_changed"]


@pytest.mark.integration
async def test_a_new_listener_starts_at_now_and_idles_with_keep_alives(
    client: AsyncClient, test_db: DbHandles, org: Org, redis: Redis
) -> None:
    await new_run(test_db, org)
    await relay(test_db, org, redis)
    for after in (None, "not-an-id"):
        status, body = await listen(client, org, after=after)
        assert status == 200
        assert changes(body) == []
        assert sse.KEEP_ALIVE in body


@pytest.mark.integration
async def test_live_updates_stay_inside_the_brand_and_organization(
    client: AsyncClient, test_db: DbHandles, org: Org, redis: Redis
) -> None:
    run_id = await new_run(test_db, org)
    created = await client.post(
        f"{org.base}/brands", json={"name": "Second"}, headers=auth(org.owner)
    )
    second = UUID(created.json()["id"])
    elsewhere = await client.get(
        f"{runs_url(org, second)}/events",
        params={"run_id": str(run_id)},
        headers=auth(org.owner),
    )
    assert elsewhere.status_code == 404
    limited, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer", [second])
    blocked = await client.get(f"{runs_url(org)}/events", headers=auth(limited))
    assert blocked.status_code == 404
    stranger = await make_org(client)
    theirs = await client.get(
        f"{stranger.base}/brands/{stranger.brand_id}/workflows/events",
        params={"run_id": str(run_id)},
        headers=auth(stranger.owner),
    )
    assert theirs.status_code == 404
    assert (await client.get(f"{runs_url(org)}/events")).status_code == 401


async def _readers(redis: Redis) -> set[str]:
    clients = await redis.client_list()
    return {str(c.get("id")) for c in clients if str(c.get("cmd", "")).lower() == "xread"}


async def reading_the_stream(redis: Redis, already: set[str]) -> None:
    """Waits (up to 20 s) until a connection not in ``already`` is blocked reading an events
    stream. A reader another test left blocked counts for nothing: with any reader at all,
    the full suite on CI revoked before this request began (404)."""
    async with asyncio.timeout(20):
        while True:
            if await _readers(redis) - already:
                return
            await asyncio.sleep(0.05)


@pytest.mark.integration
async def test_a_member_removed_while_listening_gets_nothing_more(
    test_db: DbHandles, org: Org, redis: Redis
) -> None:
    """Security round (web #2): access is read again while the stream is open, so a
    member removed mid-stream gets no event published after the removal."""
    settings = Settings(environment="ci", events_stream_seconds=4, events_heartbeat_seconds=1)
    async for short in make_client(test_db, settings=settings):
        sub, membership_id = await add_member(test_db, org.org_id, org.owner_id, "viewer")
        already = await _readers(redis)
        listening = asyncio.create_task(short.get(f"{runs_url(org)}/events", headers=auth(sub)))
        # Revoke only once the stream is open (its reader waits in XREAD): a fixed sleep lost
        # the race on a busy CI runner and the request was refused before it began (404).
        await reading_the_stream(redis, already)
        async with test_db.owner_engine.begin() as conn:
            await conn.execute(
                text("UPDATE membership SET status = 'revoked' WHERE id = :m"),
                {"m": membership_id},
            )
        await redis.xadd(
            stream.stream_key(org.org_id),
            {
                "event": json.dumps(
                    event("workflow.state_changed", to="paused")
                    | {"brandId": str(org.brand_id), "entity": "workflow_instance"}
                )
            },
        )
        response = await listening
        assert response.status_code == 200
        assert changes(response.text) == []


@pytest.mark.integration
async def test_a_reader_waits_longer_than_redis_default_read_timeout(org: Org) -> None:
    # redis-py 8 times out socket reads after 5 seconds by default, so a quiet stream with
    # a 15 second heartbeat ended every live update with TimeoutError after 5 seconds.
    client = stream.reader_client(str(get_settings().redis_url), longest_block_seconds=6)
    try:
        events = stream.EventStream(client)
        newest = await events.latest(org.org_id)
        assert await events.read(org.org_id, newest, block_ms=6_000) == []
    finally:
        await client.aclose()


def test_the_api_reader_outlasts_the_longest_heartbeat() -> None:
    from mos.main import create_app

    longest = Settings.model_fields["events_heartbeat_seconds"].metadata
    most = max(getattr(m, "le", 0) for m in longest)
    app = create_app(get_settings().model_copy(update={"events_heartbeat_seconds": most}))
    kwargs = app.state.events._redis.connection_pool.connection_kwargs
    assert kwargs["socket_timeout"] > most
