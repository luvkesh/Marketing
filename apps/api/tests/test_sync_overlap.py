"""Two syncs of one ad account at the same time (a manual "Sync now" while the automatic
first sync after connecting is still running) store each reading once: the second waits for
the first and then sees what it stored, so only one current row per reading exists."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import date, timedelta
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from mos.connectors.sdk import ObservationDraft, SyncResult, SyncWindow
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.measurement import service as measurement
from mos.measurement.models import DataSource, MetricObservation
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_api_governance import Org
from tests.test_budget_spend import connect
from tests.test_budget_spend import org as org

LAST = date(2091, 3, 31)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def result(first: date) -> tuple[SyncWindow, SyncResult]:
    days = [first + timedelta(days=i) for i in range((LAST - first).days + 1)]
    drafts = tuple(ObservationDraft("clicks", d, d, "day", value=10 + d.day) for d in days)
    raw = json.dumps({"from": str(first)}).encode()
    return SyncWindow(first, LAST), SyncResult(raw, "application/json", drafts)


@pytest.mark.integration
async def test_overlapping_syncs_of_one_account_store_each_reading_once(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore, org: Org
) -> None:
    acct = await connect(client, org)
    source_id = UUID(acct.raw["data_source_id"])
    ctx = org.ctx()
    first_done = asyncio.Event()

    async def ingest(first: date, hold: bool) -> None:
        window, res = result(first)
        async with tenant_session(ctx, test_db.app_maker) as session:
            source = await session.get(DataSource, source_id)
            assert source is not None
            await measurement.ingest_connector_sync(
                session, ctx, s3_store, source, resource="overlap", window=window, result=res
            )
            if hold:
                # Still in its transaction: the other sync starts before this one commits.
                first_done.set()
                await asyncio.sleep(0.5)

    async def second() -> None:
        await first_done.wait()
        await ingest(date(2091, 1, 1), hold=False)

    # The automatic first sync (last days) and "Sync now" (a longer window) overlap.
    await asyncio.gather(ingest(date(2091, 3, 28), hold=True), second())

    newer = aliased(MetricObservation)
    async with tenant_session(ctx, test_db.app_maker) as session:
        per_day = (
            await session.execute(
                select(MetricObservation.period_start, func.count())
                .where(
                    MetricObservation.data_source_id == source_id,
                    MetricObservation.metric_key == "clicks",
                    MetricObservation.period_start >= date(2091, 1, 1),
                    ~select(newer.id).where(newer.supersedes_id == MetricObservation.id).exists(),
                )
                .group_by(MetricObservation.period_start)
            )
        ).all()
    assert len(per_day) == 90
    assert {n for _, n in per_day} == {1}
