"""Generated videos (OD-16): a person asks for a clip; a ``video_job`` is queued, the
``VideoGeneration`` workflow has the media gateway make it (the deterministic fake here),
the MP4 becomes a version of a video asset through the upload checks, and it is billed per
second in the model ledger only once made. The same request returns the same job, or the
version already made."""

import asyncio
import os
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.creative import video_inspect
from mos.creative.inspect import InspectError
from mos.model_gateway.media import (
    MediaGateway,
    MediaRoute,
    VideoRequest,
    build_media_gateway,
    standard_media_prices,
)
from mos.model_gateway.models import ModelUsage
from mos.model_gateway.providers.fake_media import FakeMediaProvider, tiny_mp4
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.video import VideoGenerationWorkflow, VideoReport, VideoRunRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.doubles import ScriptedScanner
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team

TRAIN = {"title": "Train", "prompt": "A small train climbs misty hills at dawn"}
FAKE_VIDEO = MediaRoute("fake", "fake-video-1")


# --- MP4 checks --------------------------------------------------------------------------


def test_an_mp4_is_measured_from_its_boxes() -> None:
    facts = video_inspect.inspect(tiny_mp4(1280, 720, 5))
    assert (facts.width, facts.height, facts.duration_ms) == (1280, 720, 5000)
    assert video_inspect.detect(tiny_mp4(720, 1280, 9)) == "video/mp4"


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"", "empty_file"),
        (b"\x89PNG\r\n\x1a\n" + b"\x00" * 20, "unsupported_type"),
        (tiny_mp4(1280, 720, 5)[:60], "unreadable_video"),
        (tiny_mp4(1280, 720, 5).replace(b"vide", b"soun"), "unreadable_video"),
        (tiny_mp4(1280, 720, 900), "video_too_long"),
        (tiny_mp4(0, 720, 5), "unreadable_video"),
    ],
)
def test_other_files_are_refused(data: bytes, code: str) -> None:
    with pytest.raises(InspectError) as raised:
        video_inspect.inspect(data)
    assert raised.value.code == code


# --- the gateway ---------------------------------------------------------------------------


def test_video_requests_are_checked_and_priced_per_second() -> None:
    bad: list[dict[str, Any]] = [
        {"seconds": 7},
        {"aspect_ratio": "4:5"},
        {"resolution": "1080p"},
        {"prompt": " "},
    ]
    for fields in bad:
        with pytest.raises(ValueError, match=r"video|ratio|resolution|prompt"):
            VideoRequest(**{"prompt": "A train", **fields})
    gateway = build_media_gateway(Settings(environment="ci"))
    assert gateway is not None
    assert gateway.video_routes == (FAKE_VIDEO,)
    assert gateway.video_cost(FAKE_VIDEO, VideoRequest("A", seconds=9)) == 900_000_000
    assert gateway.video_cost(FAKE_VIDEO, VideoRequest("A", resolution="540p")) == 250_000_000
    with pytest.raises(ValueError, match="without a price"):
        MediaGateway(
            {"fake": FakeMediaProvider()},
            [MediaRoute("fake", "fake-image-1")],
            standard_media_prices(),
            video_routes=[MediaRoute("fake", "unpriced-video")],
        )


# --- the API and the workflow --------------------------------------------------------------


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, scanner=scanner):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def ask(t: Team, who: str = "marketer", **fields: Any) -> Any:
    return await t.call(who, "POST", "/assets/videos", {**TRAIN, **fields})


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


@pytest.mark.integration
async def test_a_request_queues_one_job_and_the_same_request_returns_it(
    t: Team, test_db: DbHandles
) -> None:
    first = await ask(t)
    assert first.status_code == 202, first.text
    out = first.json()
    assert (out["reused"], out["version"], out["asset"]["kind"]) == (False, None, "video")
    job = out["job"]
    assert (job["status"], job["cost_nanos"], job["asset_version_id"]) == ("queued", 0, None)
    assert job["request"] == {
        "prompt": TRAIN["prompt"],
        "aspect_ratio": "16:9",
        "seconds": 5,
        "resolution": "720p",
        "loop": False,
        "start_version_id": None,
    }
    again = (await ask(t)).json()
    assert (again["reused"], again["job"]["id"]) == (True, job["id"])
    other = (await ask(t, seconds=9)).json()
    assert other["job"]["id"] != job["id"]
    listed = (await t.call("viewer", "GET", "/video-jobs")).json()
    assert [j["id"] for j in listed] == [other["job"]["id"], job["id"]]
    shown = await t.call("viewer", "GET", f"/video-jobs/{job['id']}")
    assert shown.json()["status"] == "queued"
    assert (await t.call("viewer", "GET", f"/video-jobs/{uuid7()}")).status_code == 404
    async with tenant_session(system(t), test_db.app_maker) as s:
        events = await s.scalars(
            select(OutboxEvent.entity_id).where(
                OutboxEvent.event_type == "creative.video_requested"
            )
        )
        assert {str(e) for e in events} == {job["id"], other["job"]["id"]}


@pytest.mark.integration
async def test_refusals_and_no_provider(
    client: AsyncClient,
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    scanner: ScriptedScanner,
) -> None:
    assert problem(await ask(t, seconds=7)) == (422, "validation_failed")
    assert problem(await ask(t, title=None)) == (422, "title_required")
    assert problem(await ask(t, start_version_id=str(uuid7()))) == (404, "not_found")
    assert (await ask(t, who="viewer")).status_code == 403
    image = (
        await t.call(
            "marketer", "POST", "/assets/generations", {"title": "Hills", "prompt": "Hills"}
        )
    ).json()
    assert problem(await ask(t, asset_id=image["asset"]["id"])) == (422, "kind_not_generated")
    # A stored image of the brand can be the first frame; an archived one cannot.
    framed = (await ask(t, start_version_id=image["version"]["id"])).json()
    assert framed["job"]["request"]["start_version_id"] == image["version"]["id"]
    archived = await t.call(
        "marketer", "POST", f"/assets/{image['asset']['id']}/status", {"status": "archived"}
    )
    assert archived.status_code == 200
    unusable = await ask(t, prompt="Another", start_version_id=image["version"]["id"])
    assert problem(unusable) == (422, "start_frame_unusable")
    none = Settings(environment="ci", media_provider="none")
    async for other in make_client(test_db, store=s3_store, scanner=scanner, settings=none):
        t.client = other
        assert problem(await ask(t)) == (503, "no_video_provider")
    t.client = client


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.fixture
async def workers(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    scanner: ScriptedScanner,
) -> AsyncIterator[None]:
    deps = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        media=build_media_gateway(settings, ledger=test_db.app_maker),
        scanner=scanner,
    )
    async with (
        build_worker(temporal_client, settings, "orchestration", deps),
        build_worker(temporal_client, settings, "agents", deps),
    ):
        yield


async def run(temporal_client: Client, settings: Settings, t: Team, job_id: str) -> VideoReport:
    request = VideoRunRequest(org_id=UUID(t.org), job_id=UUID(job_id), check_seconds=1)
    handle = await temporal_client.start_workflow(
        VideoGenerationWorkflow.run,
        request,
        id=request.workflow_id,
        task_queue=task_queue(settings, "orchestration"),
    )
    report: VideoReport = await asyncio.wait_for(handle.result(), timeout=90)
    return report


async def video_usage(maker: async_sessionmaker[AsyncSession], t: Team) -> list[ModelUsage]:
    async with tenant_session(system(t), maker) as s:
        rows = await s.scalars(
            select(ModelUsage)
            .where(ModelUsage.task_type == "media.video")
            .order_by(ModelUsage.created_at, ModelUsage.attempt)
        )
        return list(rows)


@pytest.mark.integration
@pytest.mark.temporal
@pytest.mark.usefixtures("workers")
async def test_a_video_is_made_checked_billed_once_and_licensed(
    t: Team, test_db: DbHandles, temporal_client: Client, settings: Settings
) -> None:
    job = (await ask(t, aspect_ratio="9:16", tags=["monsoon"])).json()["job"]
    report = await run(temporal_client, settings, t, job["id"])
    assert report.status == "succeeded"
    assert report.asset_version_id is not None
    done = (await t.call("viewer", "GET", f"/video-jobs/{job['id']}")).json()
    assert (done["status"], done["asset_version_id"]) == ("succeeded", str(report.asset_version_id))
    assert (done["provider"], done["model"], done["cost_nanos"]) == (
        "fake",
        "fake-video-1",
        500_000_000,
    )
    version = (await t.call("viewer", "GET", f"/asset-versions/{report.asset_version_id}")).json()
    assert (version["status"], version["detected_type"], version["origin"]) == (
        "stored",
        "video/mp4",
        "generated",
    )
    assert (version["width"], version["height"], version["duration_ms"]) == (720, 1280, 5000)
    assert version["generation"]["video_job_id"] == job["id"]
    assert version["cost_nanos"] == 500_000_000
    asset = (await t.call("viewer", "GET", f"/assets/{job['asset_id']}")).json()
    assert (asset["kind"], asset["licence"]["basis"], asset["licence"]["licensor"]) == (
        "video",
        "generated",
        "fake (fake-video-1)",
    )
    usage = await video_usage(test_db.app_maker, t)
    assert [(u.status, u.cost_nanos, u.price_version) for u in usage] == [
        ("succeeded", 500_000_000, 6)
    ]
    # The same request now returns the version, at no cost, and makes nothing.
    again = (await ask(t, aspect_ratio="9:16")).json()
    assert (again["reused"], again["job"], again["version"]["id"]) == (
        True,
        None,
        str(report.asset_version_id),
    )
    # Running the workflow again for the same job changes nothing.
    other = VideoRunRequest(org_id=UUID(t.org), job_id=UUID(job["id"]), check_seconds=1)
    handle = await temporal_client.start_workflow(
        VideoGenerationWorkflow.run,
        other,
        id=f"{other.workflow_id}:again",
        task_queue=task_queue(settings, "orchestration"),
    )
    assert (await asyncio.wait_for(handle.result(), timeout=60)).status == "succeeded"
    assert len(await video_usage(test_db.app_maker, t)) == 1


@pytest.mark.integration
@pytest.mark.temporal
@pytest.mark.usefixtures("workers")
async def test_failed_refused_and_over_limit_videos_are_never_billed(
    t: Team, test_db: DbHandles, temporal_client: Client, settings: Settings
) -> None:
    failed = (await ask(t, prompt="A train [fails]")).json()["job"]
    report = await run(temporal_client, settings, t, failed["id"])
    assert (report.status, report.reason) == ("failed", "video_failed")
    refused = (await ask(t, prompt="A train [rejected]")).json()["job"]
    assert (await run(temporal_client, settings, t, refused["id"])).status == "rejected"
    busy = (await ask(t, prompt="A train [unavailable]")).json()["job"]
    assert (await run(temporal_client, settings, t, busy["id"])).status == "unavailable"
    capped = (await ask(t, max_cost_minor=10)).json()["job"]
    assert (await run(temporal_client, settings, t, capped["id"])).status == "over_budget"
    shown = {
        j["id"]: (j["status"], j["error_kind"], j["cost_nanos"])
        for j in (await t.call("viewer", "GET", "/video-jobs")).json()
    }
    assert shown == {
        failed["id"]: ("failed", "video_failed", 0),
        refused["id"]: ("rejected", "content_filtered", 0),
        busy["id"]: ("unavailable", "overloaded", 0),
        capped["id"]: ("over_budget", "over_budget", 0),
    }
    usage = await video_usage(test_db.app_maker, t)
    assert sorted((u.status, u.cost_nanos) for u in usage) == [
        ("failed", 0),
        ("failed", 0),
        ("rejected", 0),
    ]
    assets = (await t.call("viewer", "GET", "/assets?kind=video")).json()
    assert all(a["current_version"] is None for a in assets)
    # t4-2: a video that was not made leaves no empty card in the library; its outcome
    # stays in the list of videos above.
    assert assets == []
    for job in (failed, refused, busy, capped):
        asset = (await t.call("viewer", "GET", f"/assets/{job['asset_id']}")).json()
        assert asset["status"] == "archived"


@pytest.mark.integration
@pytest.mark.temporal
@pytest.mark.usefixtures("workers")
async def test_a_video_starts_only_if_it_fits_the_quota_with_videos_still_being_made(
    t: Team, test_db: DbHandles, temporal_client: Client, settings: Settings
) -> None:
    async with tenant_session(system(t), test_db.app_maker) as s:
        # 90 cents a day: one 5-second fake video (50 cents) fits, two do not.
        await s.execute(
            text(
                "INSERT INTO model_quota (id, organization_id, period, limit_minor, currency,"
                " reason, set_by) VALUES (gen_random_uuid(), :org, 'day', 90, 'USD', 'test',"
                " gen_random_uuid())"
            ),
            {"org": t.org},
        )
    # A video of another request is still being made and will cost 50 cents.
    running = (await ask(t, prompt="Another train")).json()["job"]
    async with tenant_session(system(t), test_db.app_maker) as s:
        await s.execute(
            text(
                "UPDATE video_job SET status = 'running', provider = 'fake', model = 'x',"
                " provider_job = 'x', cost_nanos = 500000000, generation_id = gen_random_uuid()"
                " WHERE id = :id"
            ),
            {"id": running["id"]},
        )
    second = (await ask(t)).json()["job"]
    report = await run(temporal_client, settings, t, second["id"])
    assert report.status == "over_budget"
    shown = (await t.call("viewer", "GET", f"/video-jobs/{second['id']}")).json()
    assert (shown["error_kind"], shown["error_detail"]) == ("quota_exceeded", "day")
