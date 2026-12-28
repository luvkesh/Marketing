"""Purging a deleted organization (backlog 1.7.2): once the deletion is due and not cancelled,
its files and every tenant row go, as the purge's own database role; the audit log, the
deletion request and a nameless organization row stay. Nothing of another organization is
touched."""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.core.config import Settings, get_settings
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.data_rights import deletion, exports
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import OrgDeletionReport, OrgDeletionRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import OrgDeletionWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from tests.conftest import DbHandles
from tests.helpers import auth, first_brand, make_client, new_org, new_sub, upload_document
from tests.test_outbox_relay import drain

pytestmark = pytest.mark.integration

Maker = async_sessionmaker[AsyncSession]


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def tenant_tables(test_db: DbHandles) -> list[str]:
    async with test_db.owner_engine.connect() as conn:
        found = await conn.execute(
            text(
                "SELECT c.relname FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "JOIN pg_attribute a ON a.attrelid = c.oid "
                "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') "
                "AND NOT c.relispartition AND a.attname = 'organization_id' "
                "ORDER BY c.relname"
            )
        )
        return [row[0] for row in found]


async def counts(test_db: DbHandles, org_id: str) -> dict[str, int]:
    """Rows per tenant table, read as the database owner (no RLS)."""
    result: dict[str, int] = {}
    async with test_db.owner_engine.connect() as conn:
        for table in await tenant_tables(test_db):
            n = await conn.scalar(
                text(f"SELECT count(*) FROM {table} WHERE organization_id = :o"),  # noqa: S608 - catalog names
                {"o": UUID(org_id)},
            )
            result[table] = int(n or 0)
    return result


async def storage_keys(test_db: DbHandles, org_id: str) -> list[str]:
    async with test_db.owner_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT storage_key FROM knowledge_document WHERE organization_id = :o "
                "UNION ALL SELECT storage_key FROM data_export "
                "WHERE organization_id = :o AND storage_key IS NOT NULL"
            ),
            {"o": UUID(org_id)},
        )
        return sorted(r[0] for r in rows)


async def busy_org(client: AsyncClient, test_db: DbHandles, store: S3ObjectStore) -> dict[str, Any]:
    """An organization with members' invitations, a stored document and a ready export."""
    owner = new_sub()
    org = await new_org(client, owner)
    brand = await first_brand(client, owner, org["id"])
    await upload_document(client, f"/api/v1/orgs/{org['id']}/brands/{brand}", owner, b"FAQ")
    invited = await client.post(
        f"/api/v1/orgs/{org['id']}/invitations",
        json={"email": f"{new_sub()}@example.test", "role": "viewer"},
        headers=auth(owner),
    )
    assert invited.status_code == 201
    asked = await client.post(f"/api/v1/orgs/{org['id']}/exports", headers=auth(owner, mfa=True))
    assert asked.status_code == 202
    built = await exports.build(
        test_db.app_maker, store, UUID(org["id"]), UUID(asked.json()["id"]), datetime.now(UTC)
    )
    assert built.status == "ready"
    return {"owner": owner, "id": org["id"], "name": org["name"]}


async def schedule(client: AsyncClient, org: dict[str, Any]) -> str:
    made = await client.post(
        f"/api/v1/orgs/{org['id']}/deletion",
        json={"confirm_name": org["name"]},
        headers=auth(org["owner"], mfa=True),
    )
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def make_due(test_db: DbHandles, deletion_id: str) -> None:
    # 30 days is too long for a test; only the database owner can move the date.
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE org_deletion SET purge_after = now() - interval '1 second' WHERE id = :i"),
            {"i": UUID(deletion_id)},
        )


async def purge(
    test_db: DbHandles, purge_maker: Maker, store: S3ObjectStore, org_id: str, deletion_id: str
) -> deletion.Purged:
    return await deletion.purge(
        test_db.app_maker, purge_maker, store, UUID(org_id), UUID(deletion_id), datetime.now(UTC)
    )


async def test_a_due_deletion_purges_everything_but_the_audit_log(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore, purge_maker: Maker
) -> None:
    org = await busy_org(client, test_db, s3_store)
    other = await busy_org(client, test_db, s3_store)
    deletion_id = await schedule(client, org)
    keys = await storage_keys(test_db, org["id"])
    assert len(keys) == 2
    other_before = await counts(test_db, other["id"])

    # Not due yet: nothing happens.
    early = await purge(test_db, purge_maker, s3_store, org["id"], deletion_id)
    assert early.status == "scheduled"
    assert all([await s3_store.head(k) for k in keys])

    await make_due(test_db, deletion_id)
    done = await purge(test_db, purge_maker, s3_store, org["id"], deletion_id)
    assert done.status == "purged"
    assert done.objects == 2
    assert done.rows["membership"] == 1
    assert done.rows["brand"] == 1

    after = await counts(test_db, org["id"])
    assert {t: n for t, n in after.items() if n} == {
        "audit_event": after["audit_event"],
        "org_deletion": 1,
    }
    assert after["audit_event"] > 0
    for key in keys:
        assert await s3_store.head(key) is None
    # The other organization is untouched.
    assert await counts(test_db, other["id"]) == other_before
    assert all([await s3_store.head(k) for k in await storage_keys(test_db, other["id"])])

    async with test_db.owner_engine.connect() as conn:
        tombstone = (
            await conn.execute(
                text("SELECT name, legal_name, status FROM organization WHERE id = :o"),
                {"o": UUID(org["id"])},
            )
        ).one()
        request = (
            await conn.execute(
                text("SELECT status, purged_at FROM org_deletion WHERE id = :i"),
                {"i": UUID(deletion_id)},
            )
        ).one()
        actions = (
            await conn.scalars(
                text(
                    "SELECT action FROM audit_event WHERE organization_id = :o "
                    "AND entity_id = :i ORDER BY seq"
                ),
                {"o": UUID(org["id"]), "i": UUID(deletion_id)},
            )
        ).all()
    assert tuple(tombstone) == (deletion.TOMBSTONE_NAME, None, "deleted")
    assert request.status == "purged"
    assert request.purged_at is not None
    assert actions == ["org.deletion_scheduled", "org.purge_started", "org.purged"]

    # The former owner no longer reaches it.
    gone = await client.get(f"/api/v1/orgs/{org['id']}", headers=auth(org["owner"]))
    assert gone.status_code in (403, 404)
    # Run again (a retried activity): nothing more to do.
    again = await purge(test_db, purge_maker, s3_store, org["id"], deletion_id)
    assert (again.status, again.objects) == ("purged", 0)


async def test_the_purge_also_deletes_objects_no_row_refers_to(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore, purge_maker: Maker
) -> None:
    """A settled action's first raw platform answer (``<exec>.raw``, replaced in
    ``raw_storage_key`` by ``<exec>.settled.raw``), an upload's staging object, an export
    retry's orphan: no row refers to them, so the purge sweeps the organization's folders
    too. Another organization's objects stay."""
    org = await busy_org(client, test_db, s3_store)
    other = await busy_org(client, test_db, s3_store)
    deletion_id = await schedule(client, org)
    orphans = [
        f"org/{org['id']}/actions/{uuid7()}/{uuid7()}.raw",
        f"org/{org['id']}/brand/{uuid7()}/knowledge/{uuid7()}/original.incoming",
        f"exports/{org['id']}/{uuid7()}/{uuid7()}.zip",
    ]
    kept = [f"org/{other['id']}/actions/{uuid7()}/{uuid7()}.raw", f"exports/{other['id']}/x.zip"]
    for k in orphans + kept:
        await s3_store.put_once(k, b"{}", "application/json")
    await make_due(test_db, deletion_id)
    done = await purge(test_db, purge_maker, s3_store, org["id"], deletion_id)
    assert (done.status, done.objects, done.unreferenced) == ("purged", 2, len(orphans))
    for k in orphans:
        assert await s3_store.head(k) is None, k
    for k in kept:
        assert await s3_store.head(k) is not None, k
    with pytest.raises(ValueError, match="not a folder prefix"):
        await s3_store.delete_prefix("org/")
    with pytest.raises(ValueError, match="not a folder prefix"):
        await s3_store.delete_prefix("")


async def test_a_cancelled_deletion_is_never_purged(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore, purge_maker: Maker
) -> None:
    org = await busy_org(client, test_db, s3_store)
    deletion_id = await schedule(client, org)
    kept = await client.post(
        f"/api/v1/orgs/{org['id']}/deletion/cancel", headers=auth(org["owner"])
    )
    assert kept.status_code == 200
    before = await counts(test_db, org["id"])
    await make_due(test_db, deletion_id)
    done = await purge(test_db, purge_maker, s3_store, org["id"], deletion_id)
    assert done.status == "cancelled"
    assert await counts(test_db, org["id"]) == before


async def test_once_the_purge_starts_it_cannot_be_cancelled(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    org = await busy_org(client, test_db, s3_store)
    deletion_id = await schedule(client, org)
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE org_deletion SET status = 'purging' WHERE id = :i"),
            {"i": UUID(deletion_id)},
        )
    refused = await client.post(
        f"/api/v1/orgs/{org['id']}/deletion/cancel", headers=auth(org["owner"])
    )
    assert (refused.status_code, refused.json()["code"]) == (409, "purge_started")


async def test_the_purge_role_can_delete_every_tenant_table_but_the_kept_ones(
    test_db: DbHandles,
) -> None:
    """A new tenant table without ``grant_purge`` fails here, and the purge would refuse."""
    async with test_db.owner_engine.connect() as conn:
        rights = {
            table: await conn.scalar(
                text("SELECT has_table_privilege('mos_purge', :t, 'DELETE')"), {"t": table}
            )
            for table in [
                *await tenant_tables(test_db),
                "organization",
                "app_user",
                "platform_pause",
            ]
        }
    kept = deletion.KEPT_TABLES | {"app_user", "platform_pause"}
    assert sorted(t for t, ok in rights.items() if not ok) == sorted(kept)


async def test_the_purge_refuses_when_a_table_cannot_be_purged(test_db: DbHandles) -> None:
    # The app role lacks DELETE on append-only tables, so it stands in for missing grants.
    async with test_db.app_maker() as session, session.begin():
        with pytest.raises(deletion.PurgeSetupError, match=r"audit_event|action_request"):
            await deletion.purge_plan(session)


async def test_the_plan_deletes_children_before_parents(purge_maker: Maker) -> None:
    async with purge_maker() as session, session.begin():
        order = [t.name for t in await deletion.purge_plan(session)]
    assert set(order).isdisjoint(deletion.KEPT_TABLES)
    for child, parent in [
        ("approval", "action_request"),
        ("knowledge_chunk", "knowledge_document"),
        ("asset_version", "creative_asset"),
        ("asset_license", "creative_asset"),
        ("content_brief", "calendar_entry"),
        ("master_content", "content_brief"),
        ("qa_review", "master_content"),
        ("channel_adaptation", "master_content"),
        ("qa_review", "channel_adaptation"),
        ("task_dependency", "task"),
        ("integration_account", "integration_credential"),
        ("membership", "organization"),
    ]:
        if parent in order:
            assert order.index(child) < order.index(parent), (child, parent)
    assert order.index("brand") > order.index("product")
    keyed = {t.name: t.key_columns for t in await _plan(purge_maker) if t.key_columns}
    assert keyed == {
        "action_execution": ("raw_storage_key",),
        "brand_scan_picture": ("storage_key",),
        "clip_source": ("source_storage_key",),
        "asset_version": ("storage_key", "editable_source_storage_key"),
        "data_export": ("storage_key",),
        "knowledge_document": ("storage_key",),
        "research_site_read": ("listed_storage_key",),
        "research_source": ("snapshot_storage_key", "text_storage_key"),
        "sync_run": ("raw_storage_key",),
    }


async def _plan(purge_maker: Maker) -> list[deletion.PurgeTable]:
    async with purge_maker() as session, session.begin():
        return await deletion.purge_plan(session)


# --- the workflow -------------------------------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    client = Redis.from_url(str(get_settings().redis_url))
    yield client
    await client.aclose()


@pytest.fixture
async def worker(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    purge_maker: Maker,
    redis: Redis,
) -> AsyncIterator[None]:
    deps = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        purge_maker=purge_maker,
        events=redis,
    )
    async with build_worker(temporal_client, settings, "orchestration", deps):
        yield


@pytest.mark.temporal
@pytest.mark.usefixtures("worker")
async def test_the_relay_starts_the_wait_and_a_cancellation_ends_it(
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    temporal_client: Client,
    settings: Settings,
    relay_maker: Maker,
    redis: Redis,
) -> None:
    await drain(relay_maker)
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    org = await busy_org(client, test_db, s3_store)
    before_relay = await counts(test_db, org["id"])
    deletion_id = await schedule(client, org)
    try:
        assert await relay_batch(relay_maker, relay.deliver) >= 1
        request = OrgDeletionRequest(org_id=UUID(org["id"]), deletion_id=UUID(deletion_id))
        handle = temporal_client.get_workflow_handle_for(
            OrgDeletionWorkflow.run, request.workflow_id
        )
        await asyncio.sleep(0.5)
        kept = await client.post(
            f"/api/v1/orgs/{org['id']}/deletion/cancel", headers=auth(org["owner"])
        )
        assert kept.status_code == 200
        assert await relay_batch(relay_maker, relay.deliver) >= 1
        # Rechecks are a day apart, so only the relayed signal ends the wait this soon.
        report: OrgDeletionReport = await asyncio.wait_for(handle.result(), timeout=30)
        assert report.status == "cancelled"
    finally:
        await redis.delete(stream_key(UUID(org["id"])))
    after = await counts(test_db, org["id"])
    assert after["brand"] == before_relay["brand"] == 1


@pytest.mark.temporal
@pytest.mark.usefixtures("worker")
async def test_a_due_deletion_is_purged_by_the_workflow(
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    temporal_client: Client,
    settings: Settings,
    redis: Redis,
) -> None:
    org = await busy_org(client, test_db, s3_store)
    deletion_id = await schedule(client, org)
    await make_due(test_db, deletion_id)
    await redis.xadd(stream_key(UUID(org["id"])), {"id": "x"})
    request = OrgDeletionRequest(
        org_id=UUID(org["id"]), deletion_id=UUID(deletion_id), retry_seconds=1
    )
    report: OrgDeletionReport = await asyncio.wait_for(
        temporal_client.execute_workflow(
            OrgDeletionWorkflow.run,
            request,
            id=f"{request.workflow_id}:{uuid7()}",
            task_queue=task_queue(settings, "orchestration"),
        ),
        timeout=60,
    )
    assert report.status == "purged"
    assert report.objects == 2
    assert (await counts(test_db, org["id"]))["brand"] == 0
    assert await redis.exists(stream_key(UUID(org["id"]))) == 0
