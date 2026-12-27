"""Organization data export (backlog 1.7.2): an owner asks, the worker builds one ZIP of
everything the organization holds, and each download is a short-lived, audited link."""

import asyncio
import io
import json
import os
import zipfile
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.audit.models import AuditEvent
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.data_rights import exports
from mos.data_rights.models import DataExport
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import DataExportReport, DataExportRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import EXPORT_FAILED, DataExportWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, new_org, new_sub, user_id_of
from tests.test_outbox_relay import drain

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def owner_org(client: AsyncClient) -> tuple[str, str]:
    owner = new_sub()
    org = await new_org(client, owner)
    return owner, org["id"]


async def ask(client: AsyncClient, org_id: str, sub: str, *, mfa: bool = True) -> httpx.Response:
    return await client.post(f"/api/v1/orgs/{org_id}/exports", headers=auth(sub, mfa=mfa))


async def build(test_db: DbHandles, store: S3ObjectStore, org_id: str, export_id: str) -> str:
    built = await exports.build(
        test_db.app_maker, store, UUID(org_id), UUID(export_id), datetime.now(UTC)
    )
    return built.status


async def download(client: AsyncClient, org_id: str, sub: str, export_id: str) -> httpx.Response:
    return await client.post(
        f"/api/v1/orgs/{org_id}/exports/{export_id}/download", headers=auth(sub)
    )


async def fetch_zip(client: AsyncClient, org_id: str, sub: str, export_id: str) -> zipfile.ZipFile:
    link = await download(client, org_id, sub, export_id)
    assert link.status_code == 200, link.text
    async with httpx.AsyncClient() as plain:
        got = await plain.get(link.json()["url"])
    assert got.status_code == 200
    return zipfile.ZipFile(io.BytesIO(got.content))


def rows(bundle: zipfile.ZipFile, table: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in bundle.read(f"data/{table}.jsonl").splitlines()]


async def test_an_owner_exports_everything_the_organization_holds(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    owner, org_id = await owner_org(client)
    other_owner, other_org = await owner_org(client)
    # An invitation: its token hash must not leave the system.
    invited = await client.post(
        f"/api/v1/orgs/{org_id}/invitations",
        json={"email": "new.person@example.test", "role": "marketer"},
        headers=auth(owner),
    )
    assert invited.status_code == 201, invited.text

    asked = await ask(client, org_id, owner)
    assert asked.status_code == 202, asked.text
    export_id = asked.json()["id"]
    assert asked.json()["status"] == "queued"
    assert asked.json()["requested_by_email"] == f"{owner}@example.test"
    # No name given yet: the page shows the email (r1-02).
    assert asked.json()["requested_by_name"] is None
    # Not ready yet.
    early = await download(client, org_id, owner, export_id)
    assert (early.status_code, early.json()["code"]) == (409, "export_not_ready")

    assert await build(test_db, s3_store, org_id, export_id) == "ready"
    listed = (await client.get(f"/api/v1/orgs/{org_id}/exports", headers=auth(owner))).json()
    assert [e["id"] for e in listed] == [export_id]
    assert listed[0]["requested_by_name"] is None
    # Once the person names themselves (Preferences, "Your name"), the list says that name.
    named = await client.patch("/api/v1/me", json={"name": "Ravi Owner"}, headers=auth(owner))
    assert named.status_code == 200, named.text
    listed = (await client.get(f"/api/v1/orgs/{org_id}/exports", headers=auth(owner))).json()
    assert listed[0]["requested_by_name"] == "Ravi Owner"
    ready = listed[0]
    assert ready["status"] == "ready"
    assert ready["size_bytes"] > 0
    assert len(ready["sha256"]) == 64
    assert ready["tables"]["organization"] == 1
    assert ready["tables"]["brand"] == 1
    assert ready["tables"]["invitation"] == 1
    assert ready["tables"]["people"] == 1

    bundle = await fetch_zip(client, org_id, owner, export_id)
    manifest = json.loads(bundle.read("manifest.json"))
    assert manifest["format_version"] == exports.FORMAT_VERSION
    assert manifest["organization_id"] == org_id
    assert manifest["tables"] == ready["tables"]
    assert set(manifest["withheld_columns"]) == exports.WITHHELD_COLUMNS
    assert rows(bundle, "organization")[0]["id"] == org_id
    assert rows(bundle, "people") == [
        {
            "id": str(await user_id_of(client, owner)),
            "email": f"{owner}@example.test",
            "name": None,
        }
    ]
    invitation = rows(bundle, "invitation")[0]
    assert invitation["email"] == "new.person@example.test"
    assert "token_hash" not in invitation

    # Every file: only this organization's rows, and no withheld column anywhere.
    for name in bundle.namelist():
        if not name.endswith(".jsonl"):
            continue
        content = bundle.read(name).decode()
        assert other_org not in content, name
        assert other_owner not in content, name
        for row in (json.loads(line) for line in content.splitlines()):
            assert not exports.WITHHELD_COLUMNS & row.keys(), name
            if "organization_id" in row:
                assert row["organization_id"] == org_id, name

    async with tenant_session(_ctx(org_id), test_db.app_maker) as session:
        actions = (
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id == UUID(export_id))
                .order_by(AuditEvent.seq)
            )
        ).all()
    assert actions == ["data_export.requested", "data_export.ready", "data_export.downloaded"]


async def test_only_owners_export_after_a_recent_second_factor(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, org_id = await owner_org(client)
    admin, _ = await add_member(test_db, UUID(org_id), await user_id_of(client, owner), "admin")
    refused = await ask(client, org_id, admin)
    assert refused.status_code == 403
    listing = await client.get(f"/api/v1/orgs/{org_id}/exports", headers=auth(admin))
    assert listing.status_code == 403

    no_mfa = await ask(client, org_id, owner, mfa=False)
    assert no_mfa.status_code == 401
    assert no_mfa.json()["code"] == "insufficient_user_authentication"
    # Rolled back: nothing queued.
    assert (await client.get(f"/api/v1/orgs/{org_id}/exports", headers=auth(owner))).json() == []

    # Another organization's owner cannot see or download it.
    first = await ask(client, org_id, owner)
    assert first.status_code == 202
    stranger, stranger_org = await owner_org(client)
    blocked = await download(client, org_id, stranger, first.json()["id"])
    assert blocked.status_code in (403, 404)
    crossed = await download(client, stranger_org, stranger, first.json()["id"])
    assert crossed.status_code == 404


async def test_one_export_at_a_time_and_a_failed_one_can_be_asked_again(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, org_id = await owner_org(client)
    first = await ask(client, org_id, owner)
    assert first.status_code == 202
    again = await ask(client, org_id, owner)
    assert (again.status_code, again.json()["code"]) == (409, "export_in_progress")

    await exports.fail(
        test_db.app_maker, UUID(org_id), UUID(first.json()["id"]), "it broke", datetime.now(UTC)
    )
    listed = (await client.get(f"/api/v1/orgs/{org_id}/exports", headers=auth(owner))).json()
    assert (listed[0]["status"], listed[0]["error"]) == ("failed", "it broke")
    failed = await download(client, org_id, owner, first.json()["id"])
    assert (failed.status_code, failed.json()["code"]) == (409, "export_not_ready")
    assert (await ask(client, org_id, owner)).status_code == 202


async def test_an_export_stuck_in_the_queue_is_shown_and_asking_again_stops_it(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, org_id = await owner_org(client)
    first = (await ask(client, org_id, owner)).json()
    assert first["stalled"] is False
    # Not yet stuck: still one at a time.
    assert (await ask(client, org_id, owner)).status_code == 409
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE data_export SET created_at = now() - interval '31 minutes' WHERE id = :id"
            ),
            {"id": first["id"]},
        )
    listed = (await client.get(f"/api/v1/orgs/{org_id}/exports", headers=auth(owner))).json()
    assert (listed[0]["status"], listed[0]["stalled"]) == ("queued", True)

    second = await ask(client, org_id, owner)
    assert second.status_code == 202, second.text
    listed = (await client.get(f"/api/v1/orgs/{org_id}/exports", headers=auth(owner))).json()
    assert [(e["id"], e["status"]) for e in listed] == [
        (second.json()["id"], "queued"),
        (first["id"], "failed"),
    ]
    assert listed[1]["error"] == exports.STALLED_ERROR
    async with tenant_session(_ctx(org_id), test_db.app_maker) as session:
        failed = await session.scalar(
            select(AuditEvent).where(
                AuditEvent.organization_id == UUID(org_id),
                AuditEvent.action == "data_export.failed",
            )
        )
        assert failed is not None
        assert failed.data["stalled"] is True


async def test_a_ready_export_expires_and_a_retry_changes_nothing(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    owner, org_id = await owner_org(client)
    export_id = (await ask(client, org_id, owner)).json()["id"]
    assert await build(test_db, s3_store, org_id, export_id) == "ready"
    async with tenant_session(_ctx(org_id), test_db.app_maker) as session:
        before = await session.get(DataExport, UUID(export_id))
        assert before is not None
        key = before.storage_key
    # Built again (a retried activity): the stored export stays as it was.
    assert await build(test_db, s3_store, org_id, export_id) == "ready"
    async with tenant_session(_ctx(org_id), test_db.app_maker) as session:
        after = await session.get(DataExport, UUID(export_id))
        assert after is not None
        assert after.storage_key == key
    # A late failure report does not undo it either.
    await exports.fail(test_db.app_maker, UUID(org_id), UUID(export_id), "late", datetime.now(UTC))

    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE data_export SET expires_at = now() - interval '1 second' WHERE id = :i"),
            {"i": UUID(export_id)},
        )
    listed = (await client.get(f"/api/v1/orgs/{org_id}/exports", headers=auth(owner))).json()
    assert listed[0]["status"] == "expired"
    gone = await download(client, org_id, owner, export_id)
    assert (gone.status_code, gone.json()["code"]) == (409, "export_expired")


async def test_an_export_too_large_is_refused(
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, org_id = await owner_org(client)
    export_id = (await ask(client, org_id, owner)).json()["id"]
    monkeypatch.setattr(exports, "MAX_BYTES", 10)
    with pytest.raises(exports.ExportTooLargeError):
        await build(test_db, s3_store, org_id, export_id)


def test_values_are_written_as_json() -> None:
    line = exports._line(
        {
            "id": UUID(int=1),
            "at": datetime(2026, 12, 13, tzinfo=UTC),
            "bytes": b"\x00\x01",
            "nested": {"ids": [UUID(int=2)]},
        }
    )
    assert json.loads(line) == {
        "at": "2026-12-13T00:00:00+00:00",
        "bytes": "AAE=",
        "id": "00000000-0000-0000-0000-000000000001",
        "nested": {"ids": ["00000000-0000-0000-0000-000000000002"]},
    }


def _ctx(org_id: str) -> OrgContext:
    return OrgContext(org_id=UUID(org_id), actor_type="system", actor_id=None)


# --- the workflow -------------------------------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.fixture
async def worker(
    temporal_client: Client, settings: Settings, test_db: DbHandles, s3_store: S3ObjectStore
) -> AsyncIterator[None]:
    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None)
    async with build_worker(temporal_client, settings, "orchestration", deps):
        yield


@pytest.mark.temporal
@pytest.mark.usefixtures("worker")
async def test_the_relay_starts_the_build(
    client: AsyncClient,
    temporal_client: Client,
    settings: Settings,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    await drain(relay_maker)
    owner, org_id = await owner_org(client)
    export_id = (await ask(client, org_id, owner)).json()["id"]
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    try:
        assert await relay_batch(relay_maker, relay.deliver) >= 1
        request = DataExportRequest(org_id=UUID(org_id), export_id=UUID(export_id))
        handle = temporal_client.get_workflow_handle_for(
            DataExportWorkflow.run, request.workflow_id
        )
        report: DataExportReport = await asyncio.wait_for(handle.result(), timeout=60)
        assert report.status == "ready"
        assert report.tables["organization"] == 1
    finally:
        await redis.delete(stream_key(UUID(org_id)))
        await redis.aclose()
    listed = (await client.get(f"/api/v1/orgs/{org_id}/exports", headers=auth(owner))).json()
    assert listed[0]["status"] == "ready"


@pytest.mark.temporal
@pytest.mark.usefixtures("worker")
async def test_a_failed_build_is_recorded_with_a_safe_reason(
    client: AsyncClient,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def broken(*_args: object) -> exports.Built:
        raise RuntimeError("connection to 10.0.0.5 refused")  # internal detail

    for case, reason in (("too_large", None), ("broken", EXPORT_FAILED)):
        owner, org_id = await owner_org(client)
        export_id = (await ask(client, org_id, owner)).json()["id"]
        with monkeypatch.context() as patch:
            if case == "too_large":
                patch.setattr(exports, "MAX_BYTES", 10)
            else:
                patch.setattr(exports, "build", broken)
            request = DataExportRequest(
                org_id=UUID(org_id), export_id=UUID(export_id), retry_seconds=1
            )
            report = await asyncio.wait_for(
                temporal_client.execute_workflow(
                    DataExportWorkflow.run,
                    request,
                    id=f"{request.workflow_id}:{uuid7()}",
                    task_queue=task_queue(settings, "orchestration"),
                    execution_timeout=timedelta(minutes=5),
                ),
                timeout=60,
            )
        assert report.status == "failed"
        listed = (await client.get(f"/api/v1/orgs/{org_id}/exports", headers=auth(owner))).json()
        assert listed[0]["status"] == "failed"
        if reason is None:
            assert "not supported yet" in listed[0]["error"]
        else:
            assert listed[0]["error"] == reason
