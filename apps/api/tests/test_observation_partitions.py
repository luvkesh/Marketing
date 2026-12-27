"""metric_observation monthly partitions (backlog 9.5.3, migration 0148)."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import aliased

from mos.core.db import OrgContext, tenant_session
from mos.measurement.models import DataSource, MetricObservation, SyncRun
from mos.measurement.partitions import add_months, ensure
from tests.conftest import DbHandles, TwoTenants

pytestmark = pytest.mark.integration


def ctx_for(org_id: UUID, user_id: UUID) -> OrgContext:
    return OrgContext(org_id=org_id, actor_type="user", actor_id=user_id, user_id=user_id)


async def _observe(
    test_db: DbHandles, ctx: OrgContext, brand_id: UUID, day: date, *, correct: bool = False
) -> tuple[UUID, UUID | None]:
    """One observation on ``day`` (and, with ``correct``, a correction of it)."""
    async with tenant_session(ctx, test_db.app_maker) as session:
        source = DataSource(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            kind="manual",
            name="sheet",
            data_realm="live",
        )
        session.add(source)
        await session.flush()
        run = SyncRun(
            organization_id=ctx.org_id,
            data_source_id=source.id,
            window_start=day,
            window_end=day,
            status="succeeded",
            idempotency_key=f"k-{source.id}",
            raw_storage_key="raw",
            raw_sha256="0" * 64,
        )
        session.add(run)
        await session.flush()

        def row(value: int, supersedes: UUID | None) -> MetricObservation:
            return MetricObservation(
                organization_id=ctx.org_id,
                brand_id=brand_id,
                data_source_id=source.id,
                sync_run_id=run.id,
                metric_key="sessions",
                period_start=day,
                period_end=day,
                grain="day",
                value=Decimal(value),
                value_status="present",
                dimensions={},
                data_realm="live",
                supersedes_id=supersedes,
            )

        first = row(10, None)
        session.add(first)
        await session.flush()
        second = None
        if correct:
            second = row(12, first.id)
            session.add(second)
            await session.flush()
        return first.id, second.id if second else None


async def _partition_of(test_db: DbHandles, row_id: UUID) -> str:
    async with test_db.owner_engine.connect() as conn:
        found = await conn.scalar(
            text("SELECT tableoid::regclass::text FROM metric_observation WHERE id = :id"),
            {"id": row_id},
        )
    assert found is not None
    return str(found)


def test_add_months() -> None:
    assert add_months(date(2026, 12, 17), 1) == date(2027, 1, 1)
    assert add_months(date(2026, 1, 31), -1) == date(2025, 12, 1)
    assert add_months(date(2026, 3, 5), -36) == date(2023, 3, 1)


async def test_rows_land_in_their_month(test_db: DbHandles, two_tenants: TwoTenants) -> None:
    a = two_tenants.a
    ctx = ctx_for(a.organization.id, two_tenants.user_a)
    today = datetime.now(UTC).date()
    row_id, _ = await _observe(test_db, ctx, a.brand.id, today)
    assert await _partition_of(test_db, row_id) == f"metric_observation_{today:%Y_%m}"


async def test_old_rows_move_out_of_the_default_partition(
    test_db: DbHandles, two_tenants: TwoTenants
) -> None:
    a = two_tenants.a
    ctx = ctx_for(a.organization.id, two_tenants.user_a)
    day = date(2001, 2, 14)  # before every partition the migration made
    old, correction = await _observe(test_db, ctx, a.brand.id, day, correct=True)
    assert correction is not None
    assert await _partition_of(test_db, old) == "metric_observation_default"

    async with test_db.owner_engine.begin() as conn:
        report = await ensure(conn, day, months_back=0, months_ahead=0)
    assert report.made == 1
    assert (report.first, report.last) == (date(2001, 2, 1), date(2001, 2, 1))
    assert await _partition_of(test_db, old) == "metric_observation_2001_02"
    assert await _partition_of(test_db, correction) == "metric_observation_2001_02"

    # Running it again makes nothing; the correction still points at the row it corrects.
    async with test_db.owner_engine.begin() as conn:
        assert (await ensure(conn, day, months_back=0, months_ahead=0)).made == 0
    async with tenant_session(ctx, test_db.app_maker) as session:
        newer = aliased(MetricObservation)
        pair = (
            await session.execute(
                select(MetricObservation.id, newer.id)
                .join(newer, newer.supersedes_id == MetricObservation.id)
                .where(MetricObservation.id == old)
            )
        ).one()
    assert tuple(pair) == (old, correction)


async def test_a_row_is_corrected_once(test_db: DbHandles, two_tenants: TwoTenants) -> None:
    a = two_tenants.a
    ctx = ctx_for(a.organization.id, two_tenants.user_a)
    old, correction = await _observe(test_db, ctx, a.brand.id, date(2026, 11, 3), correct=True)
    with pytest.raises(DBAPIError, match="supersedes_id_period_start"):
        async with tenant_session(ctx, test_db.app_maker) as session:
            await session.execute(
                text(
                    "INSERT INTO metric_observation (organization_id, brand_id, data_source_id, "
                    "sync_run_id, metric_key, period_start, period_end, grain, value, "
                    "value_status, dimensions, data_realm, supersedes_id, id) "
                    "SELECT organization_id, brand_id, data_source_id, sync_run_id, metric_key, "
                    "period_start, period_end, grain, 13, value_status, dimensions, data_realm, "
                    "supersedes_id, gen_random_uuid() FROM metric_observation WHERE id = :id"
                ),
                {"id": correction},
            )
    # A correction for another period cannot point at the row (it would be another partition).
    with pytest.raises(DBAPIError, match="fk_metric_observation_supersedes"):
        async with tenant_session(ctx, test_db.app_maker) as session:
            await session.execute(
                text(
                    "INSERT INTO metric_observation (organization_id, brand_id, data_source_id, "
                    "sync_run_id, metric_key, period_start, period_end, grain, value, "
                    "value_status, dimensions, data_realm, supersedes_id, id) "
                    "SELECT organization_id, brand_id, data_source_id, sync_run_id, metric_key, "
                    "period_start + 40, period_end + 40, grain, 13, value_status, dimensions, "
                    "data_realm, :old, gen_random_uuid() FROM metric_observation WHERE id = :old"
                ),
                {"old": old},
            )


async def test_partitions_are_reached_only_through_the_parent(
    test_db: DbHandles, two_tenants: TwoTenants
) -> None:
    a, b = two_tenants.a, two_tenants.b
    month = datetime.now(UTC).date()
    await _observe(test_db, ctx_for(b.organization.id, two_tenants.user_b), b.brand.id, month)
    ctx = ctx_for(a.organization.id, two_tenants.user_a)
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(ctx, test_db.app_maker) as session:
            await session.execute(text(f"SELECT count(*) FROM metric_observation_{month:%Y_%m}"))  # noqa: S608
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(ctx, test_db.app_maker) as session:
            await session.execute(text("SELECT count(*) FROM metric_observation_default"))
    async with tenant_session(ctx, test_db.app_maker) as session:
        orgs = set(await session.scalars(select(MetricObservation.organization_id)))
    assert orgs <= {a.organization.id}


async def test_lookups_read_only_their_months(test_db: DbHandles) -> None:
    """The store's usual read (one brand's metric over a window) reads only the window's
    months, each through an index (which index the planner picks on near-empty partitions
    varies, so that is not pinned)."""
    this = add_months(datetime.now(UTC).date(), 0)
    before, last = add_months(this, -2), add_months(this, -1)
    async with test_db.owner_engine.connect() as conn:
        await conn.execute(text("SET LOCAL enable_seqscan = off"))
        plan = await conn.scalar(
            text(
                "EXPLAIN (FORMAT JSON) SELECT * FROM metric_observation "
                "WHERE organization_id = :org AND brand_id = :brand AND data_realm = 'live' "
                "AND metric_key = 'sessions' "
                "AND period_start >= :start AND period_end <= :end AND period_start <= :end"
            ),
            {
                "org": UUID(int=1),
                "brand": UUID(int=2),
                "start": last.replace(day=10),
                "end": this.replace(day=5),
            },
        )
    document = json.dumps(plan)
    assert f"metric_observation_{last:%Y_%m}" in document
    assert f"metric_observation_{this:%Y_%m}" in document
    assert f"metric_observation_{before:%Y_%m}" not in document
    assert "metric_observation_default" not in document
    assert document.count('"Index Scan"') == 2


def test_a_deploy_makes_two_years_of_months_ahead() -> None:
    """t5-04: partitions are made at deploy only (as the schema owner, never by a worker),
    so the deploy's run reaches far enough that a year without one still has partitions."""
    from mos.cli import build_parser

    args = build_parser().parse_args(["observation-partitions"])
    assert args.months_ahead >= 24
    assert add_months(date(2026, 12, 24), args.months_ahead) >= date(2028, 12, 1)
