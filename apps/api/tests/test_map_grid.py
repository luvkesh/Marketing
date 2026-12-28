"""Map Grid: where the business comes in Google's local results at each point of a grid round
its shop. Demo checks use the twin; live checks call Places API (New) with the platform's
key from the connector worker. Only place IDs and positions are stored; a point Google did
not answer is failed with the reason, never "not found"."""

import asyncio
import json
import os
from collections.abc import AsyncIterator, Callable
from typing import Any
from uuid import UUID

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.audit.models import AuditEvent
from mos.connectors import google_places as gp
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.map_grid import grid, service
from mos.map_grid.models import MapGridCheck
from mos.orchestration import client as temporal
from mos.orchestration.map_grid import MapGridCheckWorkflow
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.worker import Dependencies, build_worker
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, team
from tests.test_outbox_relay import drain

KEY = SecretStr("places-test-key-not-real")
OWN = "ChIJownBusinessPlace01"
RIVALS = [f"ChIJrivalPlace{n:08d}" for n in range(1, 61)]
CENTRE = {"latitude": 28.6315, "longitude": 77.2167}


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


# --- the grid, in code -----------------------------------------------------------------


def test_the_grid_is_centred_on_the_business() -> None:
    assert len(grid.cells(7)) == 49
    centre = grid.Cell(3, 3)
    assert grid.offset_m(centre, 7, 1000) == (0, 0)
    assert grid.offset_m(grid.Cell(0, 0), 7, 1000) == (3000, -3000)  # north-west corner
    assert grid.offset_m(grid.Cell(6, 6), 7, 1000) == (-3000, 3000)
    lat, lng = grid.at(28.6, 77.2, grid.Cell(0, 3), 7, 1000)
    assert 28.626 < lat < 28.628  # 3 km north
    assert lng == 77.2
    lat, lng = grid.at(28.6, 77.2, grid.Cell(3, 6), 7, 1000)
    assert lat == 28.6
    assert 77.230 < lng < 77.231  # 3 km east is more degrees than 3 km north
    assert grid.radius_m(1000) == 500
    assert grid.radius_m(200) == 250


def test_numbers_count_only_points_google_answered() -> None:
    readings = [
        grid.Reading(1, 20),
        grid.Reading(3, 20),
        grid.Reading(8, 20),
        grid.Reading(None, 60),
    ]
    s = grid.summary(9, readings)
    assert (s.points, s.ranked, s.found, s.top3) == (9, 4, 3, 2)
    assert (s.average, s.top3_share) == ("4.0", "50.0")
    # Nothing answered is unknown, not zero.
    none = grid.summary(9, [])
    assert (none.average, none.top3_share) == (None, None)
    # Answered everywhere but never found: a share of 0, an average that cannot be.
    lost = grid.summary(4, [grid.Reading(None, 60)] * 4)
    assert (lost.average, lost.top3_share) == (None, "0.0")


async def test_the_twin_ranks_well_near_the_shop_and_worse_far_away() -> None:
    twin = gp.SimulatedPlaces("Hillside")
    near = await twin.ranking("travel agent", gp.DEMO_CENTRE, 500, "IN", "en", gp.DEMO_SELF)
    lat, lng = grid.at(gp.DEMO_CENTRE.latitude, gp.DEMO_CENTRE.longitude, grid.Cell(0, 0), 9, 5000)
    far = await twin.ranking("travel agent", gp.Point(lat, lng), 2500, "IN", "en", gp.DEMO_SELF)
    assert near.index(gp.DEMO_SELF) < 3
    assert gp.DEMO_SELF not in far
    again = await twin.ranking("travel agent", gp.DEMO_CENTRE, 500, "IN", "en", gp.DEMO_SELF)
    assert again == near


# --- set up and demo checks --------------------------------------------------------------


async def test_a_demo_check_ranks_every_point_at_once(t: Team, test_db: DbHandles) -> None:
    setup = (await t.call("viewer", "GET", "/map-grid/setup")).json()
    assert (setup["place_id"], setup["size"], setup["spacing_m"]) == (None, 7, 1000)
    assert setup["live"] is False
    assert "Places API" in setup["needs"]
    body = {"keywords": ["Travel  agent", "travel agent", "visa help"], "size": 5, "spacing_m": 800}
    made = await t.made("marketer", "PUT", "/map-grid/setup", body)
    assert made["keywords"] == ["Travel agent", "visa help"]  # the same word is kept once
    found = (
        await t.call("marketer", "POST", "/map-grid/find", {"query": "Hillside", "realm": "demo"})
    ).json()
    assert found["stored"] is False
    assert found["attribution"] == "Google Maps"
    assert found["candidates"][0]["place_id"] == gp.DEMO_SELF

    check = await t.made(
        "marketer", "POST", "/map-grid-checks", {"keyword": "travel AGENT", "realm": "demo"}
    )
    assert (check["status"], check["keyword"], check["data_realm"]) == (
        "done",
        "Travel agent",
        "demo",
    )
    assert len(check["cells"]) == 25
    assert all(c["status"] == "ranked" for c in check["cells"])
    middle = next(c for c in check["cells"] if (c["row"], c["col"]) == (2, 2))
    assert (middle["north_m"], middle["east_m"]) == (0, 0)
    assert middle["position"] <= 3
    corner = next(c for c in check["cells"] if (c["row"], c["col"]) == (0, 4))
    assert (corner["north_m"], corner["east_m"]) == (1600, 1600)
    summary = check["summary"]
    assert summary["points"] == 25
    assert summary["ranked"]["value"] == "25"
    assert summary["top3_share"]["classification"] == "proxy"
    assert "Maps app" in summary["top3_share"]["notes"][0]

    again = await t.call(
        "marketer", "POST", "/map-grid-checks", {"keyword": "travel agent", "realm": "demo"}
    )
    assert again.status_code == 409
    assert again.json()["code"] == "checked_today"
    other = await t.made(
        "marketer", "POST", "/map-grid-checks", {"keyword": "visa help", "realm": "demo"}
    )
    assert other["keyword"] == "visa help"

    listed = (
        await t.client.get(
            f"{t.base}/map-grid-checks",
            params={"keyword": "Travel agent"},
            headers=auth(t.subs["viewer"]),
        )
    ).json()
    assert [c["id"] for c in listed] == [check["id"]]
    ahead = (await t.call("viewer", "GET", f"/map-grid-points/{middle['id']}/ahead")).json()
    assert ahead["stored"] is False
    assert len(ahead["places"]) == 3
    assert any(p["own"] and p["name"] == "Main" for p in ahead["places"])

    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        kinds = (
            await s.scalars(
                select(AuditEvent.action)
                .where(
                    AuditEvent.action.like("map_grid.%"),
                    AuditEvent.organization_id == UUID(t.org),
                )
                .order_by(AuditEvent.seq)
            )
        ).all()
    assert kinds == ["map_grid.setup.changed", "map_grid.check.started", "map_grid.check.started"]


async def test_setup_and_checks_are_checked(t: Team) -> None:
    bad = [
        {"place_id": "not a place id!"},
        {"keywords": ["a"]},
        {"keywords": [f"word {n}" for n in range(6)]},
        {"size": 4},
        {"spacing_m": 50},
        {"region": "ZZ"},
        {"language": "English"},
    ]
    for b in bad:
        r = await t.call("marketer", "PUT", "/map-grid/setup", b)
        assert r.status_code == 422, (b, r.text)
    assert (
        await t.call("viewer", "PUT", "/map-grid/setup", {"keywords": ["agent"]})
    ).status_code == 403
    await t.made("marketer", "PUT", "/map-grid/setup", {"keywords": ["agent"]})
    unknown = await t.call(
        "marketer", "POST", "/map-grid-checks", {"keyword": "hotel", "realm": "demo"}
    )
    assert unknown.json()["code"] == "unknown_keyword"
    # Live needs the business's place first, and then the platform's key.
    live = await t.call("marketer", "POST", "/map-grid-checks", {"keyword": "agent"})
    assert (live.status_code, live.json()["code"]) == (409, "no_place")
    await t.made("marketer", "PUT", "/map-grid/setup", {"keywords": ["agent"], "place_id": OWN})
    live = await t.call("marketer", "POST", "/map-grid-checks", {"keyword": "agent"})
    assert (live.status_code, live.json()["code"]) == (409, "no_places_key")
    find = await t.call("marketer", "POST", "/map-grid/find", {"query": "Hillside"})
    assert find.json()["code"] == "no_places_key"


async def test_another_business_cannot_see_the_grid(
    t: Team, client: AsyncClient, test_db: DbHandles
) -> None:
    await t.made("marketer", "PUT", "/map-grid/setup", {"keywords": ["agent"], "size": 3})
    check = await t.made(
        "marketer", "POST", "/map-grid-checks", {"keyword": "agent", "realm": "demo"}
    )
    other = await team(client, test_db)
    assert (await other.call("owner", "GET", f"/map-grid-checks/{check['id']}")).status_code == 404
    point = check["cells"][0]["id"]
    assert (await other.call("owner", "GET", f"/map-grid-points/{point}/ahead")).status_code == 404
    assert (await other.call("owner", "GET", "/map-grid-checks")).json() == []
    assert (await other.call("owner", "GET", "/map-grid/setup")).json()["keywords"] == []


# --- live checks -----------------------------------------------------------------------------


def google(
    *, position: Callable[[float, float], int | None] = lambda lat, lng: 2, status: int = 200
) -> tuple[Callable[[httpx.Request], httpx.Response], list[httpx.Request]]:
    """Places API (New) as the docs describe it; ``position`` says where the business comes
    round a point (None: not in the 60 places)."""
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if status != 200:
            return httpx.Response(status, json={"error": {"status": "PERMISSION_DENIED"}})
        mask = request.headers["X-Goog-FieldMask"]
        if request.method == "GET" and mask == "location":
            return httpx.Response(200, json={"location": CENTRE})
        if request.method == "GET" and mask == "displayName":
            pid = request.url.path.rsplit("/", 1)[1]
            return httpx.Response(200, json={"displayName": {"text": f"Name of {pid[-4:]}"}})
        body = json.loads(request.content)
        if mask.startswith("places.id,places.displayName"):
            return httpx.Response(
                200,
                json={
                    "places": [
                        {
                            "id": OWN,
                            "displayName": {"text": "Hillside"},
                            "formattedAddress": "Delhi",
                        }
                    ]
                },
            )
        assert mask == "places.id,nextPageToken"
        circle = body["locationBias"]["circle"]
        at = position(circle["center"]["latitude"], circle["center"]["longitude"])
        ids = list(RIVALS) if at is None else [*RIVALS[: at - 1], OWN, *RIVALS[at - 1 : 59]]
        page = int(body.get("pageToken", "0"))
        chunk = ids[page * 20 : page * 20 + 20]
        more = {"nextPageToken": str(page + 1)} if page < 2 else {}
        return httpx.Response(200, json={"places": [{"id": i} for i in chunk], **more})

    return handler, calls


@pytest.fixture
async def keyed(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    handler, _ = google()
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = Settings(environment="ci", google_places_api_key=KEY)
    async for c in make_client(test_db, settings=settings, places_http=http):
        yield c
    await http.aclose()


async def live_check(t: Team, size: int = 3) -> dict[str, Any]:
    await t.made(
        "marketer", "PUT", "/map-grid/setup", {"keywords": ["agent"], "size": size, "place_id": OWN}
    )
    check = await t.made("marketer", "POST", "/map-grid-checks", {"keyword": "agent"})
    assert check["status"] == "running"
    return check


async def test_a_live_check_waits_for_the_worker_and_stores_only_ids(
    keyed: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(keyed, test_db)
    setup = (await t.call("viewer", "GET", "/map-grid/setup")).json()
    assert setup["live"] is True
    assert setup["needs"] is None
    found = (await t.call("marketer", "POST", "/map-grid/find", {"query": "Hillside Delhi"})).json()
    assert found["candidates"] == [{"place_id": OWN, "name": "Hillside", "address": "Delhi"}]
    check = await live_check(t)
    assert check["summary"]["ranked"]["status"] == "unavailable"
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        event = await s.scalar(
            select(OutboxEvent).where(OutboxEvent.event_type == service.CHECK_REQUESTED)
        )
    assert event is not None
    assert str(event.entity_id) == check["id"]

    # Second row is 1 km south of the shop: there the business is not in the 60 places.
    handler, calls = google(position=lambda lat, lng: None if lat < 28.63 else 4)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        left = await service.run(
            test_db.app_maker, UUID(t.org), UUID(check["id"]), gp.LivePlaces(KEY, http)
        )
    assert left == 0
    await service.finish(test_db.app_maker, UUID(t.org), UUID(check["id"]))
    done = (await t.call("viewer", "GET", f"/map-grid-checks/{check['id']}")).json()
    assert done["status"] == "done"
    rows = {(c["row"], c["col"]): c for c in done["cells"]}
    assert rows[(1, 1)]["position"] == 4
    assert rows[(1, 1)]["seen"] == 20
    assert rows[(2, 0)]["position"] is None
    assert rows[(2, 0)]["seen"] == 60
    assert rows[(1, 1)]["top_place_ids"] == RIVALS[:3]
    summary = done["summary"]
    assert (
        summary["found"]["value"],
        summary["top3"]["value"],
        summary["top3_share"]["value"],
    ) == (
        "6",
        "0",
        "0.0",
    )
    assert summary["average_position"]["value"] == "4.0"
    # One centre read, then one page where found and three pages where not.
    masks = [c.headers["X-Goog-FieldMask"] for c in calls]
    assert masks.count("location") == 1
    assert len(calls) == 1 + 6 + 3 * 3
    assert all(c.headers["X-Goog-Api-Key"] == KEY.get_secret_value() for c in calls)
    # Nothing from Google but place IDs is kept: no names, no coordinates.
    async with test_db.owner_engine.connect() as conn:
        found_rows = await conn.execute(
            text("SELECT row_to_json(p)::text FROM map_grid_point p WHERE check_id = :c"),
            {"c": check["id"]},
        )
        dump = list(found_rows.scalars())
    assert dump
    assert not any("Hillside" in d or "28.6" in d or "77.2" in d for d in dump)
    ahead = (await t.call("viewer", "GET", f"/map-grid-points/{rows[(1, 1)]['id']}/ahead")).json()
    assert [p["name"] for p in ahead["places"]] == [f"Name of {r[-4:]}" for r in RIVALS[:3]]


async def test_a_refused_key_fails_the_points_with_the_reason(
    keyed: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(keyed, test_db)
    check = await live_check(t)
    handler, _ = google(status=403)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await service.run(
            test_db.app_maker, UUID(t.org), UUID(check["id"]), gp.LivePlaces(KEY, http)
        )
    await service.finish(test_db.app_maker, UUID(t.org), UUID(check["id"]))
    done = (await t.call("viewer", "GET", f"/map-grid-checks/{check['id']}")).json()
    assert {c["status"] for c in done["cells"]} == {"failed"}
    assert all(c["reason"].startswith("key_refused") for c in done["cells"])
    assert KEY.get_secret_value() not in json.dumps(done)
    assert done["reason"].startswith("key_refused")
    # Missing is not zero: nothing was ranked, so nothing is counted.
    assert done["summary"]["found"]["status"] == "unavailable"
    assert done["summary"]["found"]["reason"].startswith("key_refused")


async def test_a_busy_google_keeps_ranked_points_and_tries_again(
    keyed: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(keyed, test_db)
    check = await live_check(t)
    handler, _ = google()
    answered = 0

    def busy_after_three(request: httpx.Request) -> httpx.Response:
        nonlocal answered
        answered += 1
        if answered > 4:  # the centre and three points
            return httpx.Response(429)
        return handler(request)

    org, check_id = UUID(t.org), UUID(check["id"])
    async with httpx.AsyncClient(transport=httpx.MockTransport(busy_after_three)) as http:
        left = await service.run(
            test_db.app_maker, org, check_id, gp.LivePlaces(KEY, http), last_try=False
        )
    assert left == 6
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await service.run(test_db.app_maker, org, check_id, gp.LivePlaces(KEY, http)) == 0
    await service.finish(test_db.app_maker, org, check_id)
    done = (await t.call("viewer", "GET", f"/map-grid-checks/{check['id']}")).json()
    assert {c["status"] for c in done["cells"]} == {"ranked"}


async def test_without_a_key_the_worker_fails_points_not_ranks_them(
    keyed: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(keyed, test_db)
    check = await live_check(t)
    await service.run(test_db.app_maker, UUID(t.org), UUID(check["id"]), None)
    await service.finish(test_db.app_maker, UUID(t.org), UUID(check["id"]))
    done = (await t.call("viewer", "GET", f"/map-grid-checks/{check['id']}")).json()
    assert all(c["reason"].startswith("needs_key") for c in done["cells"])


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.mark.temporal
async def test_the_worker_ranks_a_live_check(
    keyed: AsyncClient,
    temporal_client: Client,
    test_db: DbHandles,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    settings = Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")
    t = await team(keyed, test_db)
    await drain(relay_maker)
    check = await live_check(t)
    handler, _ = google()
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    deps = Dependencies(
        maker=test_db.app_maker,
        store=None,  # type: ignore[arg-type]
        limiter=None,
        ai_search_http=http,
        places_key=KEY,
    )
    try:
        async with (
            build_worker(temporal_client, settings, "orchestration", deps),
            build_worker(temporal_client, settings, "connectors", deps),
        ):
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                MapGridCheckWorkflow.run, f"map-grid-check:{check['id']}"
            )
            await asyncio.wait_for(handle.result(), timeout=120)
    finally:
        await redis.aclose()
        await http.aclose()
    done = (await t.call("viewer", "GET", f"/map-grid-checks/{check['id']}")).json()
    assert done["status"] == "done"
    assert {c["position"] for c in done["cells"]} == {2}
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        row = await s.get(MapGridCheck, UUID(check["id"]))
        assert row is not None
        assert row.finished_at is not None
