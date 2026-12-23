from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select

from mos.connectors import registry
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import Account, ApprovedAction, CapabilityProfile, ExecutionResult
from mos.connectors.simulated import SimulatedSocial
from mos.core.config import Settings, get_settings
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.governance import execution
from mos.governance import service as gateway
from mos.governance.models import ActionExecution
from mos.integrations import service, worker
from mos.integrations.models import IntegrationAccount
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of
from tests.test_api_governance import Org

pytestmark = pytest.mark.integration

SETTINGS = Settings(environment="ci")
TOKENS = service.TokenConfig(SETTINGS.execution_token_key, 300)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def make_org(client: AsyncClient) -> Org:
    owner = new_sub()
    created = await new_org(client, owner)
    brand = await first_brand(client, owner, created["id"])
    return Org(owner, UUID(created["id"]), UUID(brand), await user_id_of(client, owner))


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


async def connect(
    client: AsyncClient,
    org: Org,
    sub: str | None = None,
    account_ref: str = "demo-page",
    **extra: Any,
) -> Any:
    return await client.post(
        f"{org.base}/brands/{org.brand_id}/integrations",
        json={
            "platform": "simulated_social",
            "account_ref": account_ref,
            "display_name": "Demo page",
            **extra,
        },
        headers=auth(sub or org.owner),
    )


async def decisions(client: AsyncClient, org: Org) -> list[dict[str, Any]]:
    r = await client.get(
        f"{org.base}/brands/{org.brand_id}/action-requests", headers=auth(org.owner)
    )
    return list(r.json())


async def test_connectors_are_listed(client: AsyncClient, org: Org) -> None:
    r = await client.get(f"{org.base}/connectors", headers=auth(org.owner))
    (sim,) = [c for c in r.json() if c["platform"] == "simulated_social"]
    assert (sim["simulated"], sim["connectable"], sim["channel"]) == (True, True, "simulated")
    assert "content.publish" in sim["actions"]


async def test_connect_goes_through_the_gateway(client: AsyncClient, org: Org) -> None:
    r = await connect(client, org)
    assert r.status_code == 201, r.text
    account = r.json()
    assert (account["status"], account["data_realm"], account["channel"]) == (
        "connected",
        "demo",
        "simulated",
    )
    (decision,) = await decisions(client, org)
    assert (decision["action_type"], decision["decision"], decision["requester_type"]) == (
        "integration.connect",
        "allow",
        "user",
    )
    assert account["connect_action_id"] == decision["id"]
    # Its numbers go to a demo source that only the connector fills.
    sources = await client.get(
        f"{org.base}/brands/{org.brand_id}/measurement/sources", headers=auth(org.owner)
    )
    (source,) = sources.json()
    assert source["id"] == account["data_source_id"]
    assert (source["kind"], source["data_realm"], source["connector"]) == (
        "simulated",
        "demo",
        "simulated_social",
    )
    upload = await client.post(
        f"{org.base}/brands/{org.brand_id}/measurement/sources/{source['id']}/sync-runs",
        json={
            "idempotency_key": "manual-into-connector",
            "window_start": "2026-11-01",
            "window_end": "2026-11-01",
            "observations": [
                {
                    "metric_key": "sessions",
                    "period_start": "2026-11-01",
                    "period_end": "2026-11-01",
                    "grain": "day",
                    "value": 5,
                }
            ],
        },
        headers=auth(org.owner),
    )
    assert upload.json()["code"] == "source_not_manual"

    again = await connect(client, org)
    assert (again.status_code, again.json()["id"]) == (200, account["id"])
    assert len(await decisions(client, org)) == 1
    audit = await client.get(f"{org.base}/audit", headers=auth(org.owner))
    actions = [e["action"] for e in audit.json()["items"]]
    assert {"integration.connected", "governance.action.executed"} <= set(actions)


async def test_a_paused_org_cannot_connect_and_the_refusal_is_kept(
    client: AsyncClient, org: Org
) -> None:
    await client.post(
        f"{org.base}/governance/pauses",
        json={"scope_type": "org", "reason": "incident"},
        headers=auth(org.owner),
    )
    r = await connect(client, org)
    assert (r.status_code, r.json()["code"]) == (403, "action_not_allowed")
    assert r.json()["detail"]["reasons"][-1]["code"] == "paused"
    (decision,) = await decisions(client, org)
    assert decision["decision"] == "deny"
    listed = await client.get(
        f"{org.base}/brands/{org.brand_id}/integrations", headers=auth(org.owner)
    )
    assert listed.json() == []


async def _approve_the_waiting_one(client: AsyncClient, org: Org, approver: str) -> None:
    brand = f"{org.base}/brands/{org.brand_id}"
    waiting = await client.get(
        f"{brand}/approvals", params={"status": "pending"}, headers=auth(approver)
    )
    (approval,) = waiting.json()
    r = await client.post(
        f"{brand}/approvals/{approval['id']}/decision",
        json={"decision": "approve"},
        headers=auth(approver),
    )
    assert r.status_code == 200, r.text


async def test_a_rule_that_asks_for_approval_connects_once_approved(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    """t5-01/t5-02: a connect or disconnect a rule sends for approval says so, and pressing
    it again after the approval carries out that request once, not a new one."""
    rule = {
        "id": "accounts",
        "description": "Connecting or disconnecting the demo page needs a yes",
        "scope": {"action_types": ["integration.connect", "integration.revoke"]},
        "when": {"kind": "contains_terms", "terms": ["demo-page"]},
        "effect": "require_approval",
    }
    saved = await client.put(
        f"{org.base}/governance/policies",
        json={"rules": [rule]},
        headers=auth(org.owner, mfa=True),
    )
    assert saved.status_code == 201, saved.text
    approver, _ = await add_member(test_db, org.org_id, org.owner_id, "approver")

    asked = await connect(client, org)
    assert (asked.status_code, asked.json()["code"]) == (409, "approval_requested")
    # Pressing again before the yes points at the same request rather than asking twice.
    assert (await connect(client, org)).json()["code"] == "approval_requested"
    await _approve_the_waiting_one(client, org, approver)
    done = await connect(client, org)
    assert (done.status_code, done.json()["status"]) == (201, "connected"), done.text
    # One request, asked once and carried out once.
    (asked_once,) = [d for d in await decisions(client, org) if d["decision"] == "needs_approval"]
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        ran = list(await session.scalars(select(ActionExecution)))
    assert [e.action_request_id for e in ran] == [UUID(asked_once["id"])]

    url = f"{org.base}/brands/{org.brand_id}/integrations/{done.json()['id']}/revoke"
    held = await client.post(url, json={}, headers=auth(org.owner))
    assert held.json()["code"] == "approval_requested"
    await _approve_the_waiting_one(client, org, approver)
    gone = await client.post(url, json={}, headers=auth(org.owner))
    assert (gone.status_code, gone.json()["status"]) == (200, "revoked"), gone.text


async def test_revoke_and_reconnect(client: AsyncClient, org: Org) -> None:
    account = (await connect(client, org)).json()
    url = f"{org.base}/brands/{org.brand_id}/integrations/{account['id']}/revoke"
    r = await client.post(url, json={}, headers=auth(org.owner))
    assert r.status_code == 200, r.text
    revoked = r.json()
    assert (revoked["status"], revoked["revoked_by"]) == ("revoked", str(org.owner_id))
    source_url = f"{org.base}/brands/{org.brand_id}/measurement/sources"
    assert (await client.get(source_url, headers=auth(org.owner))).json()[0]["status"] == "revoked"
    twice = await client.post(url, json={}, headers=auth(org.owner))
    assert twice.json()["code"] == "already_revoked"

    back = await connect(client, org)
    assert (back.status_code, back.json()["id"], back.json()["status"]) == (
        201,
        account["id"],
        "connected",
    )
    assert back.json()["revoked_at"] is None
    sources = (await client.get(source_url, headers=auth(org.owner))).json()
    assert [(s["id"], s["status"]) for s in sources] == [(account["data_source_id"], "active")]
    kinds = [d["action_type"] for d in await decisions(client, org)]
    assert kinds == ["integration.connect", "integration.revoke", "integration.connect"]


async def test_connect_validation(
    client: AsyncClient, org: Org, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = await client.post(
        f"{org.base}/brands/{org.brand_id}/integrations",
        json={"platform": "myspace", "account_ref": "x", "display_name": "x"},
        headers=auth(org.owner),
    )
    assert r.json()["code"] == "unknown_platform"

    class RealPlatform(SimulatedSocial):
        profile = CapabilityProfile(
            platform="realgram",
            version="1",
            channel="realgram",
            simulated=False,
            sync_resources=(),
            metrics=(),
            actions=("content.publish",),
        )

    monkeypatch.setitem(registry.connectors(), "realgram", RealPlatform())
    r = await client.post(
        f"{org.base}/brands/{org.brand_id}/integrations",
        json={"platform": "realgram", "account_ref": "x", "display_name": "x"},
        headers=auth(org.owner),
    )
    assert r.json()["code"] == "oauth_required"
    assert await decisions(client, org) == []


@pytest.mark.parametrize(("role", "status"), [("admin", 201), ("marketer", 403), ("analyst", 403)])
async def test_who_can_connect(
    client: AsyncClient, test_db: DbHandles, org: Org, role: str, status: int
) -> None:
    member, _ = await add_member(test_db, org.org_id, org.owner_id, role)
    assert (await connect(client, org, member)).status_code == status
    listed = await client.get(
        f"{org.base}/brands/{org.brand_id}/integrations", headers=auth(member)
    )
    assert listed.status_code == 200


async def test_other_orgs_and_brands_cannot_reach_accounts(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    account = (await connect(client, org)).json()
    stranger = await make_org(client)
    h = auth(stranger.owner)
    assert (
        await client.get(f"{stranger.base}/brands/{stranger.brand_id}/integrations", headers=h)
    ).json() == []
    r = await client.post(
        f"{stranger.base}/brands/{stranger.brand_id}/integrations/{account['id']}/revoke",
        json={},
        headers=h,
    )
    assert r.status_code == 404
    second = await client.post(
        f"{org.base}/brands", json={"name": "Second"}, headers=auth(org.owner)
    )
    scoped, _ = await add_member(
        test_db, org.org_id, org.owner_id, "admin", [UUID(second.json()["id"])]
    )
    r = await client.post(
        f"{org.base}/brands/{second.json()['id']}/integrations/{account['id']}/revoke",
        json={},
        headers=auth(scoped),
    )
    assert r.status_code == 404


# --- the gateway port and the worker path --------------------------------------------------


def publish(
    org: Org, key: str, channel: str = "simulated", **payload: Any
) -> gateway.ActionRequestIn:
    return gateway.ActionRequestIn(
        brand_id=org.brand_id,
        action_type="content.publish",
        department="organic_social",
        channel=channel,
        idempotency_key=key,
        payload={"text": "Diwali fares", **payload},
    )


async def decide(test_db: DbHandles, org: Org, req: gateway.ActionRequestIn) -> Any:
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        submitted = await gateway.submit(
            session,
            ctx,
            req,
            gateway.user_requester(ctx),
            integrations=service.AccountIntegrations(),
        )
        return submitted.request


async def run(
    test_db: DbHandles,
    org: Org,
    store: S3ObjectStore,
    token: str,
    limiter: RateLimiter | None = None,
) -> ActionExecution:
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await worker.execute_allowed(session, ctx, store, TOKENS, token, limiter)


async def test_integration_state_feeds_the_gateway(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    before = await decide(test_db, org, publish(org, "s-1"))
    assert before.reasons[-1]["code"] == "integration_not_connected"
    account = (await connect(client, org)).json()
    assert (await decide(test_db, org, publish(org, "s-2"))).decision == "allow"
    other = await decide(test_db, org, publish(org, "s-3", channel="instagram"))
    assert other.reasons[-1]["code"] == "integration_not_connected"
    unsupported = await decide(
        test_db,
        org,
        gateway.ActionRequestIn(
            brand_id=org.brand_id,
            action_type="website.content_update",
            department="website_seo",
            channel="simulated",
            idempotency_key="s-4",
            payload={},
        ),
    )
    assert unsupported.reasons[-1]["code"] == "integration_scope_missing"
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await session.get(IntegrationAccount, UUID(account["id"]))
        assert row is not None
        row.status = "expired"
    expired = await decide(test_db, org, publish(org, "s-5"))
    assert expired.reasons[-1]["code"] == "integration_token_expired"


async def test_worker_executes_and_verifies(
    client: AsyncClient, test_db: DbHandles, org: Org, s3_store: S3ObjectStore
) -> None:
    await connect(client, org)
    request = await decide(test_db, org, publish(org, "w-1"))
    token = execution.issue(TOKENS.key, org.ctx(), request, 300)
    done = await run(test_db, org, s3_store, token)
    assert (done.status, done.verified) == ("succeeded", True)
    assert done.platform_ref is not None
    assert done.platform_ref.startswith("sim_")
    with pytest.raises(ProblemError) as again:
        await run(test_db, org, s3_store, token)
    assert again.value.code == "token_used"


@pytest.mark.parametrize(
    ("simulate", "status"), [("fail", "failed"), ("unknown", "unknown"), ("rate_limited", "failed")]
)
async def test_worker_records_every_outcome(
    client: AsyncClient,
    test_db: DbHandles,
    org: Org,
    s3_store: S3ObjectStore,
    simulate: str,
    status: str,
) -> None:
    await connect(client, org)
    request = await decide(test_db, org, publish(org, f"o-{simulate}", simulate=simulate))
    token = execution.issue(TOKENS.key, org.ctx(), request, 300)
    done = await run(test_db, org, s3_store, token)
    assert (done.status, done.verified) == (status, None)
    assert done.error


async def test_worker_records_unexpected_errors_as_unknown(
    client: AsyncClient,
    test_db: DbHandles,
    org: Org,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await connect(client, org)

    async def explode(
        self: SimulatedSocial, account: Account, action: ApprovedAction
    ) -> ExecutionResult:
        raise RuntimeError("socket closed after send")

    monkeypatch.setattr(SimulatedSocial, "execute", explode)
    request = await decide(test_db, org, publish(org, "boom"))
    token = execution.issue(TOKENS.key, org.ctx(), request, 300)
    done = await run(test_db, org, s3_store, token)
    assert (done.status, done.error) == ("unknown", "unexpected RuntimeError")
    # The token is spent: an unknown outcome is reconciled, never blindly retried.
    with pytest.raises(ProblemError) as again:
        await run(test_db, org, s3_store, token)
    assert again.value.code == "token_used"


async def test_refusals_before_redeeming_leave_the_token_usable(
    client: AsyncClient, test_db: DbHandles, org: Org, s3_store: S3ObjectStore
) -> None:
    account = (await connect(client, org)).json()
    request = await decide(test_db, org, publish(org, "later"))
    token = execution.issue(TOKENS.key, org.ctx(), request, 300)
    # The account is revoked between decision and execution.
    await client.post(
        f"{org.base}/brands/{org.brand_id}/integrations/{account['id']}/revoke",
        json={},
        headers=auth(org.owner),
    )
    with pytest.raises(ProblemError) as missing:
        await run(test_db, org, s3_store, token)
    assert missing.value.code == "integration_not_connected"

    await connect(client, org)
    redis = Redis.from_url(str(get_settings().redis_url))
    limiter = RateLimiter(redis, prefix=f"mos:test:{uuid7()}")
    try:
        spec = SimulatedSocial.profile.rate_limit
        for _ in range(spec.capacity):
            assert await limiter.try_acquire("simulated_social", "demo-page", spec) == 0.0
        with pytest.raises(ProblemError) as limited:
            await run(test_db, org, s3_store, token, limiter)
        assert limited.value.code == "rate_limited"
        assert limited.value.detail["retry_after_seconds"] > 0
        fresh = RateLimiter(redis, prefix=f"mos:test:{uuid7()}")
        assert (await run(test_db, org, s3_store, token, fresh)).status == "succeeded"
    finally:
        await redis.aclose()


async def test_platform_rate_limit_blocks_the_account(
    client: AsyncClient, test_db: DbHandles, org: Org, s3_store: S3ObjectStore
) -> None:
    await connect(client, org)
    request = await decide(test_db, org, publish(org, "rl", simulate="rate_limited"))
    redis = Redis.from_url(str(get_settings().redis_url))
    limiter = RateLimiter(redis, prefix=f"mos:test:{uuid7()}")
    try:
        token = execution.issue(TOKENS.key, org.ctx(), request, 300)
        done = await run(test_db, org, s3_store, token, limiter)
        assert done.status == "failed"
        wait = await limiter.try_acquire(
            "simulated_social", "demo-page", SimulatedSocial.profile.rate_limit
        )
        assert 25 < wait <= 30
    finally:
        await redis.aclose()
