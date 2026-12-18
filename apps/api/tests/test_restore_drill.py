"""Backup and restore drill checks (backlog 9.5.2): a snapshot of the live database, then
the checks a restored copy must pass. Here the "copy" is the test database itself, changed
the way a bad restore would be."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import restore_drill as drill
from tests.conftest import DbHandles, TwoTenants

Maker = async_sessionmaker[AsyncSession]


async def take(test_db: DbHandles, auditor_maker: Maker, orgs: list) -> drill.Snapshot:  # type: ignore[type-arg]
    owner_maker = async_sessionmaker(test_db.owner_engine, expire_on_commit=False)
    async with owner_maker() as owner, owner.begin(), auditor_maker() as auditor, auditor.begin():
        return await drill.snapshot(owner, auditor, datetime.now(UTC), orgs)


async def check(
    test_db: DbHandles, auditor_maker: Maker, before: drill.Snapshot, **kw: object
) -> drill.Result:
    owner_maker = async_sessionmaker(test_db.owner_engine, expire_on_commit=False)
    async with owner_maker() as owner, owner.begin(), auditor_maker() as auditor, auditor.begin():
        return await drill.verify(owner, auditor, before, **kw)  # type: ignore[arg-type]


async def test_an_intact_copy_passes_and_the_snapshot_round_trips(
    test_db: DbHandles, auditor_maker: Maker, two_tenants: TwoTenants
) -> None:
    orgs = [two_tenants.a.organization.id, two_tenants.b.organization.id]
    before = await take(test_db, auditor_maker, orgs)
    assert set(before.rows) == {str(o) for o in orgs}
    assert before.rows[str(orgs[0])]["brand"] == 1
    assert before.rows[str(orgs[0])]["membership"] == 1
    assert set(before.heads) == {str(o) for o in orgs}
    again = drill.Snapshot.from_json(json.loads(json.dumps(before.as_json())))
    assert again == before
    started = datetime.now(UTC) - timedelta(hours=1)
    result = await check(test_db, auditor_maker, again, restore_started_at=started)
    assert result.ok, result.problems
    assert result.organizations == 2
    assert result.events_checked >= 2
    assert result.rpo_seconds == 0
    assert result.rto_seconds is not None
    assert 3500 < result.rto_seconds < 3700


async def test_lost_rows_and_events_and_a_slow_restore_fail(
    test_db: DbHandles, auditor_maker: Maker, two_tenants: TwoTenants
) -> None:
    org = two_tenants.a.organization.id
    before = await take(test_db, auditor_maker, [org])
    head = before.heads[str(org)]
    # As if the copy were older than the snapshot: an extra brand and a later event the
    # copy does not hold, with a hash it cannot match.
    before.rows[str(org)]["brand"] += 1
    later = drill.Head(head.seq + 1, "f" * 64, (datetime.now(UTC) + timedelta(hours=1)).isoformat())
    before.heads[str(org)] = later
    result = await check(
        test_db,
        auditor_maker,
        before,
        restore_started_at=datetime.now(UTC) - timedelta(hours=5),
    )
    assert not result.ok
    text_ = "\n".join(result.problems)
    assert f"brand of {org}: 1 rows, snapshot 2" in text_
    assert f"audit event {org} seq {later.seq} is missing" in text_
    assert "data loss window" in text_
    assert "restore took" in text_


async def test_a_changed_event_or_another_revision_fails(
    test_db: DbHandles, auditor_maker: Maker, two_tenants: TwoTenants
) -> None:
    org = two_tenants.b.organization.id
    before = await take(test_db, auditor_maker, [org])
    head = before.heads[str(org)]
    before.heads[str(org)] = drill.Head(head.seq, "0" * 64, head.at)
    before.revision = "0000"
    result = await check(test_db, auditor_maker, before)
    assert f"audit event {org} seq {head.seq} differs" in result.problems
    assert any(p.startswith("migration revision") for p in result.problems)


def test_only_snapshot_files_are_read() -> None:
    with pytest.raises(ValueError, match="mos-restore-snapshot@1"):
        drill.Snapshot.from_json({"format": "other"})


async def test_counts_cover_every_tenant_table(test_db: DbHandles) -> None:
    owner_maker = async_sessionmaker(test_db.owner_engine, expire_on_commit=False)
    async with owner_maker() as owner, owner.begin():
        tables = await drill.tenant_tables(owner)
        total = await owner.scalar(
            text(
                "SELECT count(DISTINCT table_name) FROM information_schema.columns"
                " WHERE table_schema = 'public' AND column_name = 'organization_id'"
            )
        )
    assert {"brand", "membership", "audit_event"} <= set(tables)
    assert len(tables) <= int(total or 0)
