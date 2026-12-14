"""Batched action types (email.send): one decision, one single-use execution per batch, and
the pause and approval checked again before every batch."""

from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.governance import execution, service
from mos.governance.catalog import ACTION_TYPES
from mos.governance.models import ActionExecution, ActionRequest
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_api_governance import Connected, Org
from tests.test_execution_tokens import KEY, TTL, decide, make_org, redeem

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


async def campaign(test_db: DbHandles, org: Org, key: str = "email-campaign-1") -> ActionRequest:
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        submitted = await service.submit(
            session,
            ctx,
            service.ActionRequestIn(
                brand_id=org.brand_id,
                action_type="email.send",
                department="website_seo",
                channel="email",
                idempotency_key=key,
                payload={"email_campaign_id": "c1", "content_hash": "h", "recipients": 3},
            ),
            service.user_requester(ctx),
            integrations=Connected(),
        )
        return submitted.request


def test_only_sends_to_many_are_batched() -> None:
    assert {k for k, a in ACTION_TYPES.items() if a.batched} == {
        "email.send",
        "whatsapp.broadcast",
    }


async def test_each_batch_is_executed_once(test_db: DbHandles, org: Org) -> None:
    request = await campaign(test_db, org)
    assert request.decision == "allow"
    first = execution.issue(KEY, org.ctx(), request, TTL, batch=1)
    assert first.startswith("v2.")
    one = await redeem(test_db, org, first)
    assert (one.action.batch, one.execution.batch) == (1, 1)
    assert one.action.idempotency_key == "email-campaign-1:batch:1"
    with pytest.raises(ProblemError) as again:
        await redeem(test_db, org, execution.issue(KEY, org.ctx(), request, TTL, batch=1))
    assert again.value.code == "token_used"
    two = await redeem(test_db, org, execution.issue(KEY, org.ctx(), request, TTL, batch=2))
    assert two.action.batch == 2
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        count = await session.scalar(
            select(func.count()).where(ActionExecution.action_request_id == request.id)
        )
    assert count == 2


async def test_batches_are_only_for_batched_types(test_db: DbHandles, org: Org) -> None:
    post = await decide(test_db, org)
    with pytest.raises(ProblemError) as refused:
        execution.issue(KEY, org.ctx(), post, TTL, batch=1)
    assert refused.value.code == "batch_mismatch"
    sends = await campaign(test_db, org)
    with pytest.raises(ProblemError) as unbatched:
        execution.issue(KEY, org.ctx(), sends, TTL)
    assert unbatched.value.code == "batch_mismatch"

    token = execution.issue(KEY, org.ctx(), sends, TTL, batch=3)
    _, request_id, batch, expires, signature = token.split(".")
    forged = [
        f"v2.{request_id}.4.{expires}.{signature}",  # the signature covers the batch
        f"v2.{request_id}.0.{expires}.{signature}",
        f"v1.{request_id}.{expires}.{signature}",
        f"v2.{post.id}.{batch}.{expires}.{signature}",
    ]
    for bad in forged:
        with pytest.raises(ProblemError) as caught:
            await redeem(test_db, org, bad)
        assert caught.value.code == "token_invalid", bad
    assert execution.request_id_of(token) == sends.id
    assert execution.request_id_of("v2.nope.1.2.3") is None


async def test_a_pause_stops_the_next_batch(test_db: DbHandles, org: Org) -> None:
    request = await campaign(test_db, org)
    await redeem(test_db, org, execution.issue(KEY, org.ctx(), request, TTL, batch=1))
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        switch, _ = await service.pause(
            session, ctx, scope_type="channel", brand_id=org.brand_id, scope_key="email",
            reason="stop the newsletter",
        )  # fmt: skip
    token = execution.issue(KEY, org.ctx(), request, TTL, batch=2)
    with pytest.raises(ProblemError) as paused:
        await redeem(test_db, org, token)
    assert paused.value.code == "paused"
    async with tenant_session(ctx, test_db.app_maker) as session:
        await service.release(session, ctx, switch.id, "resolved")
    assert (await redeem(test_db, org, token)).execution.batch == 2
