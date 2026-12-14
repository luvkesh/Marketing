import hashlib
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from mos.connectors.sdk import Account, ExecutionResult
from mos.connectors.simulated import SimulatedSocial
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import S3ObjectStore
from mos.governance import execution, service
from mos.governance.models import ActionRequest
from tests.conftest import DbHandles
from tests.helpers import first_brand, make_client, new_org, new_sub, user_id_of
from tests.test_api_governance import Connected, Org, publish

pytestmark = pytest.mark.integration

KEY = Settings(environment="ci").execution_token_key
TTL = 300


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def make_org(client: AsyncClient) -> Org:
    owner = new_sub()
    created = await new_org(client, owner)
    brand = await first_brand(client, owner, created["id"])
    return Org(owner, UUID(created["id"]), UUID(brand), await user_id_of(client, owner))


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


async def decide(
    test_db: DbHandles, org: Org, key: str = "exec-1", **fields: object
) -> ActionRequest:
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        submitted = await service.submit(
            session,
            ctx,
            publish(org, key, **fields),
            service.user_requester(ctx),
            integrations=Connected(),
        )
        return submitted.request


async def redeem(
    test_db: DbHandles, org: Org, token: str, ctx: OrgContext | None = None, now: int | None = None
) -> execution.Redeemed:
    ctx = ctx or org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await execution.redeem(session, ctx, KEY, token, now=now)


async def test_allowed_action_is_redeemed_once(test_db: DbHandles, org: Org) -> None:
    request = await decide(test_db, org)
    token = execution.issue(KEY, org.ctx(), request, TTL)
    redeemed = await redeem(test_db, org, token)
    assert redeemed.action.action_request_id == request.id
    assert redeemed.action.payload_hash == request.payload_hash
    assert redeemed.action.idempotency_key == "exec-1"
    assert dict(redeemed.action.payload) == {"text": "Monsoon fares to Goa"}
    assert redeemed.execution.status == "executing"
    with pytest.raises(ProblemError) as again:
        await redeem(test_db, org, token)
    assert again.value.code == "token_used"


async def test_only_allowed_decisions_get_tokens(test_db: DbHandles, org: Org) -> None:
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        denied = await service.submit(
            session, ctx, publish(org, "no-integration"), service.user_requester(ctx)
        )
    assert denied.request.decision == "deny"
    with pytest.raises(ProblemError) as refused:
        execution.issue(KEY, ctx, denied.request, TTL)
    assert refused.value.code == "not_allowed"


async def test_forged_tampered_and_expired_tokens_fail(test_db: DbHandles, org: Org) -> None:
    request = await decide(test_db, org)
    other = await decide(test_db, org, "exec-2", payload={"text": "another post"})
    token = execution.issue(KEY, org.ctx(), request, TTL)
    version, request_id, expires, signature = token.split(".")
    forged = [
        "",
        "not-a-token",
        f"v0.{request_id}.{expires}.{signature}",
        f"{version}.{other.id}.{expires}.{signature}",  # signature is bound to the request
        f"{version}.{request_id}.{int(expires) + 600}.{signature}",  # and to the expiry
        f"{version}.{request_id}.{expires}.{signature[:-2]}AA",
        execution.issue(b"some-other-key-0123456789abcdef", org.ctx(), request, TTL),
    ]
    for bad in forged:
        with pytest.raises(ProblemError) as invalid:
            await redeem(test_db, org, bad)
        assert invalid.value.code == "token_invalid", bad
    with pytest.raises(ProblemError) as expired:
        await redeem(test_db, org, token, now=int(expires) + 1)
    assert expired.value.code == "token_expired"
    # Failed attempts do not use the token up.
    assert (await redeem(test_db, org, token)).execution.status == "executing"


async def test_another_organization_cannot_redeem(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    request = await decide(test_db, org)
    token = execution.issue(KEY, org.ctx(), request, TTL)
    stranger = await make_org(client)
    with pytest.raises(ProblemError) as refused:
        await redeem(test_db, stranger, token, ctx=stranger.ctx())
    assert refused.value.code == "token_invalid"


async def test_a_pause_after_the_decision_stops_execution(test_db: DbHandles, org: Org) -> None:
    request = await decide(test_db, org)
    token = execution.issue(KEY, org.ctx(), request, TTL)
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        switch, _ = await service.pause(
            session, ctx, scope_type="brand", brand_id=org.brand_id, scope_key=None, reason="stop"
        )
    with pytest.raises(ProblemError) as paused:
        await redeem(test_db, org, token)
    assert (paused.value.code, paused.value.title) == (
        "paused",
        "actions are paused at brand scope",
    )
    async with tenant_session(ctx, test_db.app_maker) as session:
        await service.release(session, ctx, switch.id, "resolved")
    assert (await redeem(test_db, org, token)).execution.status == "executing"


async def test_simulated_execution_is_recorded_and_verified(
    test_db: DbHandles, org: Org, s3_store: S3ObjectStore
) -> None:
    request = await decide(test_db, org)
    token = execution.issue(KEY, org.ctx(), request, TTL)
    sim = SimulatedSocial()
    account = Account(org.org_id, org.brand_id, "sim-acct", "demo")
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        redeemed = await execution.redeem(session, ctx, KEY, token)
        result = await sim.execute(account, redeemed.action)
        verification = await sim.verify_execution(account, redeemed.action, result)
        done = await execution.record(session, ctx, s3_store, redeemed, result, verification)
        assert (done.status, done.verified) == ("succeeded", True)
        assert done.platform_ref == result.platform_ref
        assert done.finished_at is not None
        assert done.raw_storage_key is not None
        stored = await s3_store.read(done.raw_storage_key, 10_000)
        assert hashlib.sha256(stored).hexdigest() == done.raw_sha256
        with pytest.raises(ProblemError) as twice:
            await execution.record(session, ctx, s3_store, redeemed, result, verification)
        assert twice.value.code == "already_recorded"


@pytest.mark.parametrize(
    ("result", "verified"),
    [
        (ExecutionResult("succeeded", "ref-1", b"{}"), False),  # no verification: not done
        (ExecutionResult("failed", None, b'{"error":"x"}', "x"), None),
        (ExecutionResult("unknown", None, b"", "timeout after send"), None),
    ],
)
async def test_unverified_failed_and_unknown_outcomes(
    test_db: DbHandles,
    org: Org,
    s3_store: S3ObjectStore,
    result: ExecutionResult,
    verified: bool | None,
) -> None:
    request = await decide(test_db, org, f"outcome-{result.status}")
    token = execution.issue(KEY, org.ctx(), request, TTL)
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        redeemed = await execution.redeem(session, ctx, KEY, token)
        done = await execution.record(session, ctx, s3_store, redeemed, result, None)
    assert (done.status, done.verified, done.error) == (result.status, verified, result.error)
    assert (done.raw_storage_key is None) == (result.raw == b"")


async def test_executions_are_never_deleted(test_db: DbHandles, org: Org) -> None:
    request = await decide(test_db, org)
    await redeem(test_db, org, execution.issue(KEY, org.ctx(), request, TTL))
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(org.ctx(), test_db.app_maker) as session:
            await session.execute(text("DELETE FROM action_execution"))


def test_hosted_environments_need_a_real_secret() -> None:
    hosted = {
        "environment": "staging",
        "av_scanner": "clamd",
        "embedding_provider": "bedrock_cohere",
    }
    with pytest.raises(ValidationError, match="EXECUTION_TOKEN_SECRET"):
        Settings(**hosted)  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="32"):
        Settings(**hosted, execution_token_secret=SecretStr("short"))  # type: ignore[arg-type]
    ok = Settings(**hosted, execution_token_secret=SecretStr("x" * 40))  # type: ignore[arg-type]
    assert ok.execution_token_key == b"x" * 40
