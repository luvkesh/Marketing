"""Capturing a public web page into research (backlog 3.1.3): a person asks for a URL, the
worker reads it once (robots.txt, no private addresses, 2 MB) and keeps a snapshot that
findings cite; refusals and failures are recorded with their reason. The fake web from
test_research_fetch stands in for DNS and HTTP."""

import asyncio
import hashlib
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.audit.models import AuditEvent
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import WebCaptureReport, WebCaptureRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import WebCaptureWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from mos.research import capture as captures
from mos.research.models import ResearchCapture
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of
from tests.test_outbox_relay import drain
from tests.test_research import brand, finding, reference
from tests.test_research_fetch import HTML, FakeWeb

pytestmark = pytest.mark.integration

URL = "https://example.test/report?x=1"


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def site() -> FakeWeb:
    web = FakeWeb()
    web.site("example.test", robots="User-agent: *\nDisallow: /private\n")
    web.text("example.test", "/report?x=1", HTML, "text/html; charset=utf-8")
    web.text("example.test", "/private/plan", HTML, "text/html")
    web.text(
        "example.test", "/app", b"<html><body><script>render()</script></body></html>", "text/html"
    )
    web.text(
        "example.test",
        "/latin",
        "Caf\xe9 bookings".encode("latin-1"),
        "text/plain; charset=ISO-8859-1",
    )
    web.site("intranet.test", "10.0.0.8", robots=404)
    return web


async def ask(client: AsyncClient, b: dict[str, str], url: str = URL) -> httpx.Response:
    return await client.post(f"{b['base']}/captures", json={"url": url}, headers=auth(b["owner"]))


async def run(
    test_db: DbHandles, store: S3ObjectStore, web: FakeWeb, b: dict[str, str], capture_id: str
) -> captures.Outcome:
    return await captures.capture(
        test_db.app_maker, store, web.fetcher(), UUID(b["org"]), UUID(capture_id)
    )


async def test_a_page_is_read_once_into_a_source_that_findings_cite(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    web = site()
    asked = await ask(client, b, "HTTPS://Example.test/report?x=1#top")
    assert asked.status_code == 202, asked.text
    capture = asked.json()
    assert (capture["url"], capture["status"], capture["source_id"]) == (URL, "requested", None)
    again = await ask(client, b)
    assert again.status_code == 409
    assert again.json()["code"] == "capture_in_progress"
    assert again.json()["detail"] == {"capture_id": capture["id"]}

    done = await run(test_db, s3_store, web, b, capture["id"])
    assert done.status == "captured"
    shown = (
        await client.get(f"{b['base']}/captures/{capture['id']}", headers=auth(b["owner"]))
    ).json()
    assert shown["status"] == "captured"
    assert shown["source_id"] == str(done.source_id)
    assert shown["finished_at"] is not None

    sources = (
        await client.get(f"{b['base']}/sources?kind=web_page", headers=auth(b["owner"]))
    ).json()
    assert len(sources) == 1
    page = sources[0]
    assert page["id"] == shown["source_id"]
    assert (page["kind"], page["title"], page["url"], page["publisher"]) == (
        "web_page",
        "Monsoon travel 2026",
        URL,
        "example.test",
    )
    assert page["content_hash"] == hashlib.sha256(HTML).hexdigest()
    assert page["max_grade"] == "C"
    assert page["has_snapshot"] is True
    assert page["data_realm"] == "live"
    assert abs(datetime.fromisoformat(page["retrieved_at"]) - datetime.now(UTC)) < timedelta(
        minutes=1
    )

    # The snapshot: its text, and the bytes as fetched, both as plain-text attachments.
    for form, expected in (
        ("text", b"Hill station bookings rose 12% in July."),
        ("original", HTML),
    ):
        link = await client.get(
            f"{b['base']}/sources/{page['id']}/snapshot?form={form}", headers=auth(b["owner"])
        )
        assert link.status_code == 200, link.text
        assert link.headers["cache-control"] == "no-store"
        async with httpx.AsyncClient() as raw:
            got = await raw.get(link.json()["url"])
        assert expected in got.content
        assert got.headers["content-type"].startswith("text/plain")
        assert "attachment" in got.headers["content-disposition"]

    # Asked again for the same capture, nothing is fetched: findings cite the snapshot.
    before = len(web.requests)
    assert (await run(test_db, s3_store, web, b, capture["id"])).status == "captured"
    assert len(web.requests) == before

    # A public page is secondary evidence, like a reference.
    too_strong = await client.post(
        f"{b['base']}/findings", json=finding(page["id"], grade="B"), headers=auth(b["owner"])
    )
    assert too_strong.status_code == 422
    assert too_strong.json()["detail"] == {"best_allowed": "C"}
    cited = await client.post(
        f"{b['base']}/findings", json=finding(page["id"]), headers=auth(b["owner"])
    )
    assert cited.status_code == 201, cited.text
    assert cited.json()["sources"][0]["source"]["url"] == URL

    # Once it is done, the page can be read again later: a new snapshot with its own date.
    assert (await ask(client, b)).status_code == 202

    async with tenant_session(
        OrgContext(org_id=UUID(b["org"]), actor_type="system", actor_id=None), test_db.app_maker
    ) as session:
        actions = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id.in_([UUID(capture["id"]), UUID(page["id"])]))
                .order_by(AuditEvent.seq)
            )
        )
    assert actions == [
        "research.capture_requested",
        "research.source_added",
        "research.page_captured",
    ]


@pytest.mark.parametrize(
    ("url", "reason", "detail"),
    [
        ("https://example.test/private/plan", "robots_txt", "https://example.test/robots.txt"),
        ("http://intranet.test/", "private_address", "intranet.test"),
        ("https://example.test/app", "no_text", None),
        ("https://example.test/missing", "http_status", "404"),
        ("https://nowhere.test/", "unknown_host", "nowhere.test"),
    ],
)
async def test_a_refusal_is_recorded_with_its_reason(
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    url: str,
    reason: str,
    detail: str | None,
) -> None:
    b = await brand(client)
    capture = (await ask(client, b, url)).json()
    done = await run(test_db, s3_store, site(), b, capture["id"])
    assert (done.status, done.reason) == ("refused", reason)
    shown = (
        await client.get(f"{b['base']}/captures/{capture['id']}", headers=auth(b["owner"]))
    ).json()
    assert (shown["status"], shown["reason"], shown["source_id"]) == ("refused", reason, None)
    if detail is not None:
        assert shown["detail"] == detail
    assert (await client.get(f"{b['base']}/sources", headers=auth(b["owner"]))).json() == []


async def test_another_charset_is_read_as_text(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    capture = (await ask(client, b, "https://example.test/latin")).json()
    done = await run(test_db, s3_store, site(), b, capture["id"])
    assert done.status == "captured"
    link = (
        await client.get(f"{b['base']}/sources/{done.source_id}/snapshot", headers=auth(b["owner"]))
    ).json()
    async with httpx.AsyncClient() as raw:
        assert (await raw.get(link["url"])).content.decode() == "Café bookings"


async def test_a_page_that_cannot_be_reached_is_recorded_as_failed(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    capture = (await ask(client, b)).json()
    done = await captures.fail(
        test_db.app_maker, UUID(b["org"]), UUID(capture["id"]), "timeout", "example.test"
    )
    assert (done.status, done.reason) == ("failed", "timeout")
    shown = (await client.get(f"{b['base']}/captures", headers=auth(b["owner"]))).json()
    assert [(c["status"], c["reason"], c["detail"]) for c in shown] == [
        ("failed", "timeout", "example.test")
    ]
    # A finished capture is not changed again.
    assert (
        await captures.fail(test_db.app_maker, UUID(b["org"]), UUID(capture["id"]), "dns")
    ).reason == "timeout"


@pytest.mark.parametrize(
    ("url", "why"),
    [
        ("ftp://example.test/file", "unsupported_scheme"),
        ("https://user:pw@example.test/", "credentials_in_url"),
        ("https://example.test:8443/", "port_not_allowed"),
        ("not a url", "unsupported_scheme"),
    ],
)
async def test_the_url_is_checked_when_asked(client: AsyncClient, url: str, why: str) -> None:
    b = await brand(client)
    refused = await ask(client, b, url)
    assert refused.status_code == 422
    assert (refused.json()["code"], refused.json()["detail"]) == ("url_not_allowed", why)
    assert (await client.get(f"{b['base']}/captures", headers=auth(b["owner"]))).json() == []


async def test_viewers_read_captures_and_other_tenants_see_nothing(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    capture = (await ask(client, b)).json()
    done = await run(test_db, s3_store, site(), b, capture["id"])
    viewer, _ = await add_member(
        test_db, UUID(b["org"]), await user_id_of(client, b["owner"]), "viewer"
    )
    listed = await client.get(f"{b['base']}/captures", headers=auth(viewer))
    assert [c["id"] for c in listed.json()] == [capture["id"]]
    snapshot = await client.get(
        f"{b['base']}/sources/{done.source_id}/snapshot", headers=auth(viewer)
    )
    assert snapshot.status_code == 200
    denied = await client.post(f"{b['base']}/captures", json={"url": URL}, headers=auth(viewer))
    assert denied.status_code == 403
    # Another organization's owner cannot reach this brand's captures or snapshots.
    other = new_sub()
    other_org = await new_org(client, other)
    for path in (f"/captures/{capture['id']}", "/captures", f"/sources/{done.source_id}/snapshot"):
        resp = await client.get(f"{b['base']}{path}", headers=auth(other))
        assert resp.status_code in (403, 404), path
    # Nor through its own brand, with the ids.
    other_brand = await first_brand(client, other, other_org["id"])
    own = f"/api/v1/orgs/{other_org['id']}/brands/{other_brand}/research"
    assert (
        await client.get(f"{own}/captures/{capture['id']}", headers=auth(other))
    ).status_code == 404
    assert (
        await client.get(f"{own}/sources/{done.source_id}/snapshot", headers=auth(other))
    ).status_code == 404
    assert (await client.get(f"{own}/captures", headers=auth(other))).json() == []


async def test_only_captured_pages_have_a_snapshot(client: AsyncClient) -> None:
    b = await brand(client)
    made = await client.post(f"{b['base']}/sources", json=reference(), headers=auth(b["owner"]))
    resp = await client.get(
        f"{b['base']}/sources/{made.json()['id']}/snapshot", headers=auth(b["owner"])
    )
    assert resp.status_code == 409
    assert resp.json()["code"] == "no_snapshot"
    assert made.json()["has_snapshot"] is False


async def test_the_database_keeps_a_capture_consistent(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    capture = (await ask(client, b)).json()
    ctx = OrgContext(org_id=UUID(b["org"]), actor_type="system", actor_id=None)
    for change in (
        {"status": "captured"},
        {"status": "refused"},
        {"finished_at": None, "status": "failed", "reason": "dns"},
    ):
        with pytest.raises(IntegrityError):
            async with tenant_session(ctx, test_db.app_maker) as session:
                row = await session.get(ResearchCapture, UUID(capture["id"]))
                assert row is not None
                for key, value in change.items():
                    setattr(row, key, value)
    # Requests are kept: the app cannot delete one.
    with pytest.raises(DBAPIError):
        async with tenant_session(ctx, test_db.app_maker) as session:
            await session.execute(
                text("DELETE FROM research_capture WHERE id = :i"), {"i": capture["id"]}
            )


# --- the workflow -------------------------------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.fixture
def web() -> FakeWeb:
    return site()


@pytest.fixture
async def workers(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    web: FakeWeb,
) -> AsyncIterator[None]:
    deps = Dependencies(
        maker=test_db.app_maker, store=s3_store, limiter=None, fetcher=web.fetcher()
    )
    async with (
        build_worker(temporal_client, settings, "orchestration", deps),
        build_worker(temporal_client, settings, "connectors", deps),
    ):
        yield


@pytest.mark.temporal
@pytest.mark.usefixtures("workers")
async def test_the_relay_starts_the_capture(
    client: AsyncClient,
    temporal_client: Client,
    settings: Settings,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    await drain(relay_maker)
    b = await brand(client)
    capture = (await ask(client, b)).json()
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    try:
        assert await relay_batch(relay_maker, relay.deliver) >= 1
        request = WebCaptureRequest(org_id=UUID(b["org"]), capture_id=UUID(capture["id"]))
        handle = temporal_client.get_workflow_handle_for(
            WebCaptureWorkflow.run, request.workflow_id
        )
        report: WebCaptureReport = await asyncio.wait_for(handle.result(), timeout=60)
    finally:
        await redis.delete(stream_key(UUID(b["org"])))
        await redis.aclose()
    assert report.status == "captured"
    shown = (
        await client.get(f"{b['base']}/captures/{capture['id']}", headers=auth(b["owner"]))
    ).json()
    assert shown["source_id"] == str(report.source_id)


@pytest.mark.temporal
@pytest.mark.usefixtures("workers")
async def test_an_unreachable_page_is_retried_then_failed(
    client: AsyncClient, temporal_client: Client, settings: Settings, web: FakeWeb
) -> None:
    calls = 0

    def down(_r: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ConnectError("connection refused")

    web.answer("example.test", "/down", down)
    b = await brand(client)
    capture = (await ask(client, b, "https://example.test/down")).json()
    request = WebCaptureRequest(
        org_id=UUID(b["org"]), capture_id=UUID(capture["id"]), retry_seconds=1, attempts=2
    )
    report = await asyncio.wait_for(
        temporal_client.execute_workflow(
            WebCaptureWorkflow.run,
            request,
            id=f"{request.workflow_id}:{uuid7()}",
            task_queue=task_queue(settings, "orchestration"),
            execution_timeout=timedelta(minutes=5),
        ),
        timeout=60,
    )
    assert (report.status, report.reason) == ("failed", "unreachable")
    assert calls == 2
    shown = (
        await client.get(f"{b['base']}/captures/{capture['id']}", headers=auth(b["owner"]))
    ).json()
    assert (shown["status"], shown["reason"], shown["detail"]) == (
        "failed",
        "unreachable",
        "example.test",
    )
