"""Sending one batch of an allowed email.send through the connector worker (backlog 6.5.5):
each batch is its own execution, a message is never asked of the provider twice, and an
interrupted batch leaves its messages unknown."""

import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient

from mos.connectors import registry
from mos.connectors.simulated.email import SimulatedEmail
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import S3ObjectStore
from mos.governance import execution
from mos.governance import service as gateway
from mos.governance.models import ActionRequest
from mos.iam import service as iam
from mos.integrations import service as integrations
from mos.integrations import worker
from tests.conftest import DbHandles
from tests.connector_conformance import email_message
from tests.helpers import make_client, user_id_of
from tests.test_calendar import Team, team
from tests.test_publications import connect

pytestmark = pytest.mark.integration

SETTINGS = Settings(environment="ci")
TOKENS = integrations.TokenConfig(SETTINGS.execution_token_key, 300)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def twin() -> SimulatedEmail:
    found = registry.connectors()["simulated_email"]
    assert isinstance(found, SimulatedEmail)
    return found


async def owner_ctx(t: Team, test_db: DbHandles) -> OrgContext:
    owner = await user_id_of(t.client, t.subs["owner"])
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        return await iam.context_for(s, UUID(t.org), owner)


async def decided(t: Team, test_db: DbHandles, key: str, **payload: Any) -> ActionRequest:
    ctx = await owner_ctx(t, test_db)
    async with tenant_session(ctx, test_db.app_maker) as session:
        submitted = await gateway.submit(
            session,
            ctx,
            gateway.ActionRequestIn(
                brand_id=UUID(t.brand),
                action_type="email.send",
                department="website_seo",
                channel="email",
                idempotency_key=key,
                payload={"content_hash": "c" * 64, "recipients": 3, **payload},
            ),
            gateway.user_requester(ctx),
            integrations=integrations.AccountIntegrations(),
        )
        return submitted.request


async def send(
    t: Team,
    test_db: DbHandles,
    store: S3ObjectStore,
    request: ActionRequest,
    batch: int,
    account: dict[str, Any],
    *to: str,
) -> worker.BatchSent:
    ctx = await owner_ctx(t, test_db)
    domain = twin().domain_of(account["account_ref"])
    messages = tuple(email_message(f"{request.id}:{n}", a, domain) for n, a in enumerate(to))
    token = execution.issue(TOKENS.key, ctx, request, TOKENS.ttl_seconds, batch=batch)
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await worker.send_batch(
            session, ctx, store, TOKENS, token, account_id=UUID(account["id"]), messages=messages
        )


async def test_a_batch_is_one_execution_with_each_message_s_outcome(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    account = await connect(t, "simulated_email", f"news-{t.org[:8]}")
    request = await decided(t, test_db, f"mail-{t.org}")
    assert request.decision == "allow"
    done = await send(
        t, test_db, s3_store, request, 1, account, "asha@example.test", "fail+ravi@example.test"
    )
    assert [r.status for r in done.results] == ["sent", "failed"]
    assert (done.execution.status, done.execution.verified) == ("succeeded", True)
    assert done.execution.verification_detail == (
        "the provider took 1 of 2 messages; delivery comes by events"
    )
    raw = await s3_store.read(done.execution.raw_storage_key or "", 100_000)
    assert "@" not in raw.decode()
    assert [r["status"] for r in json.loads(raw)] == ["sent", "failed"]

    # The same batch cannot run twice; the next one can.
    with pytest.raises(ProblemError) as again:
        await send(t, test_db, s3_store, request, 1, account, "asha@example.test")
    assert again.value.code == "token_used"
    second = await send(t, test_db, s3_store, request, 2, account, "lost+meera@example.test")
    assert second.execution.status == "unknown"
    assert [r.status for r in second.results] == ["unknown"]


async def test_an_interrupted_batch_leaves_every_message_unknown(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    account = await connect(t, "simulated_email", f"news-{t.org[:8]}")
    request = await decided(t, test_db, f"mail-{t.org}", simulate="transient")
    done = await send(
        t, test_db, s3_store, request, 1, account, "asha@example.test", "ravi@example.test"
    )
    assert [r.status for r in done.results] == ["unknown", "unknown"]
    assert done.execution.status == "unknown"


async def test_a_refused_batch_sends_nothing(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    account = await connect(t, "simulated_email", f"news-{t.org[:8]}:rate_limited")
    request = await decided(t, test_db, f"mail-{t.org}")
    done = await send(t, test_db, s3_store, request, 1, account, "asha@example.test")
    assert done.results == ()
    assert done.execution.status == "failed"
    site = await connect(t, "simulated_wordpress", f"wp-{t.org[:8]}")
    with pytest.raises(ProblemError) as wrong:
        await send(t, test_db, s3_store, request, 2, site, "asha@example.test")
    assert wrong.value.code == "integration_not_connected"
