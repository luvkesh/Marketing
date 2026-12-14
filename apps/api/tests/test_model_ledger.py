"""Spend that happened is never lost (P2 chaos finding): with a ledger sessionmaker, each
attempt's ``model_usage`` row commits on its own, even when the caller's transaction does not."""

from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.core.db import tenant_session
from mos.model_gateway.models import ModelTranscript
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import ProviderUnavailableError
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org
from tests.test_model_gateway import BACKUP_PRICES, REQUEST, ROUTES, Scripted, done, ledger


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


class CallerFailedError(RuntimeError):
    pass


@pytest.mark.integration
async def test_costs_survive_a_caller_that_never_commits(test_db: DbHandles, org: Org) -> None:
    primary = Scripted(ProviderUnavailableError("down"))
    backup = Scripted(done("ok", input_tokens=2_000, output_tokens=300))
    gateway = Gateway(
        {"anthropic": primary, "backup": backup}, ROUTES, BACKUP_PRICES, ledger=test_db.app_maker
    )
    with pytest.raises(CallerFailedError):
        async with tenant_session(org.ctx(), test_db.app_maker) as session:
            generation = await gateway.generate(session, org.ctx(), REQUEST, brand_id=org.brand_id)
            assert generation.status == "succeeded"
            raise CallerFailedError  # the worker dies before its transaction commits

    rows = await ledger(test_db, org, generation.generation_id)
    assert [(r.attempt, r.status) for r in rows] == [(1, "failed"), (2, "succeeded")]
    assert rows[1].cost_nanos == generation.cost_nanos > 0
    # Transcripts belong to the caller's work and went with it.
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        kept = await session.scalars(
            select(ModelTranscript).where(ModelTranscript.usage_id.in_([r.id for r in rows]))
        )
        assert list(kept) == []


@pytest.mark.integration
async def test_committed_calls_keep_their_transcripts(test_db: DbHandles, org: Org) -> None:
    gateway = Gateway(
        {"anthropic": Scripted(done("ok")), "backup": Scripted()},
        ROUTES,
        BACKUP_PRICES,
        ledger=test_db.app_maker,
    )
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        generation = await gateway.generate(session, org.ctx(), REQUEST, brand_id=org.brand_id)
    (row,) = await ledger(test_db, org, generation.generation_id)
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        transcript = await session.scalar(
            select(ModelTranscript).where(ModelTranscript.usage_id == row.id)
        )
    assert transcript is not None
    assert transcript.brand_id == org.brand_id
