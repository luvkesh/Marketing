"""Meta's webhooks (First Hello part 4, step 1): one address for every connected Instagram
account and Facebook Page. Only a body Meta signed is read; each change is kept once per
organization whose account it names; a change the account reads (its comments) starts a
read at once; nothing a customer wrote is kept from the notice."""

import hashlib
import hmac
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from temporalio.client import Client

from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.integrations import meta_webhooks
from mos.integrations.meta_webhook_models import MetaNotice
from mos.orchestration.relay import Relay
from mos.orchestration.workflows import IntegrationSyncWorkflow
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_publications import connect

SECRET = "meta-app-secret-for-tests"  # noqa: S105 (a test value)
VERIFY = "verify-token-for-tests"
HOOK = "/api/v1/hooks/meta"
NOW = datetime(2026, 12, 29, 10, 0, tzinfo=UTC)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    settings = Settings(
        environment="ci",
        meta_app_secret=SecretStr(SECRET),
        meta_webhook_verify_token=SecretStr(VERIFY),
    )
    async for c in make_client(test_db, store=s3_store, settings=settings):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def body_of(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload).encode()


def signature(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def post(client: AsyncClient, payload: dict[str, Any], secret: str = SECRET) -> Any:
    body = body_of(payload)
    return await client.post(
        HOOK,
        content=body,
        headers={
            "X-Hub-Signature-256": signature(body, secret),
            "Content-Type": "application/json",
        },
    )


def ig_comment(account: str, comment: str, media: str = "m-1") -> dict[str, Any]:
    return {
        "object": "instagram",
        "entry": [
            {
                "id": account,
                "time": 1_798_538_400,
                "changes": [
                    {
                        "field": "comments",
                        "value": {
                            "id": comment,
                            "text": "Do you go to Spiti?",
                            "from": {"id": "u-1", "username": "traveller"},
                            "media": {"id": media, "media_product_type": "FEED"},
                        },
                    }
                ],
            }
        ],
    }


def messages(obj: str, account: str, *items: dict[str, Any]) -> dict[str, Any]:
    return {
        "object": obj,
        "entry": [{"id": account, "time": 1_798_538_400, "messaging": list(items)}],
    }


def message(sender: str, recipient: str, mid: str, **extra: Any) -> dict[str, Any]:
    return {
        "sender": {"id": sender},
        "recipient": {"id": recipient},
        "timestamp": 1_798_538_400_123,
        "message": {"mid": mid, "text": "Hi, is the Goa trip still on?", **extra},
    }


async def notices(test_db: DbHandles, t: Team) -> list[MetaNotice]:
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        return list(await s.scalars(select(MetaNotice).order_by(MetaNotice.created_at)))


async def events(test_db: DbHandles, t: Team) -> list[OutboxEvent]:
    async with test_db.owner_engine.connect() as conn:
        rows = await conn.execute(
            select(OutboxEvent).where(
                OutboxEvent.organization_id == UUID(t.org),
                OutboxEvent.event_type == meta_webhooks.EVENT,
            )
        )
        return [OutboxEvent(**dict(r._mapping)) for r in rows]


# --- what is read from a body ----------------------------------------------------------------


def test_only_the_changes_we_use_are_read_and_echoes_are_left_out() -> None:
    body = body_of(
        messages(
            "page",
            "p-1",
            message("c-9", "p-1", "mid-1"),
            message("p-1", "c-9", "mid-2", is_echo=True),
            message("c-9", "p-1", "mid-3", is_deleted=True),
            {
                "sender": {"id": "c-9"},
                "timestamp": 1_798_538_400_000,
                "message_edit": {"mid": "mid-1", "text": "edited", "num_edit": 1},
            },
            {"sender": {"id": "c-9"}, "timestamp": 1_798_538_400_000, "read": {"mid": "mid-1"}},
        )
    )
    found = meta_webhooks.parse(body, NOW)
    assert [(n.channel, n.kind, n.ref, n.parent_ref, n.verb) for n in found] == [
        ("facebook", "message", "mid-1", "c-9", "add"),
        ("facebook", "message_deleted", "mid-3", "c-9", "delete"),
        ("facebook", "message_edited", "mid-1", "c-9", "edit1"),
    ]
    # Milliseconds and seconds are both Meta's clock.
    assert found[0].happened_at == datetime.fromtimestamp(1_798_538_400.123, UTC)
    feed = {
        "object": "page",
        "entry": [
            {
                "id": "p-1",
                "time": 1_798_538_400,
                "changes": [
                    {
                        "field": "feed",
                        "value": {
                            "item": "comment",
                            "verb": "add",
                            "comment_id": "c_1",
                            "post_id": "p_1",
                        },
                    },
                    {
                        "field": "feed",
                        "value": {
                            "item": "comment",
                            "verb": "remove",
                            "comment_id": "c_1",
                            "post_id": "p_1",
                        },
                    },
                    {"field": "feed", "value": {"item": "reaction", "verb": "add"}},
                ],
            }
        ],
    }
    comments = meta_webhooks.parse(body_of(feed), NOW)
    assert [(n.kind, n.ref, n.verb, n.parent_ref) for n in comments] == [
        ("comment", "c_1", "add", "p_1"),
        ("comment", "c_1", "remove", "p_1"),
    ]
    # Not Meta's shape: nothing, and no error.
    assert meta_webhooks.parse(b"not json", NOW) == []
    assert meta_webhooks.parse(b'{"object": "whatsapp_business_account", "entry": []}', NOW) == []


def test_the_signature_is_over_the_body_as_sent() -> None:
    body = b'{"object":"page","entry":[]}'
    assert meta_webhooks.signed(body, signature(body), SECRET)
    assert not meta_webhooks.signed(body + b" ", signature(body), SECRET)
    assert not meta_webhooks.signed(body, signature(body, "other"), SECRET)
    assert not meta_webhooks.signed(body, signature(body), None)
    assert not meta_webhooks.signed(body, "", SECRET)


# --- the address -----------------------------------------------------------------------------


@pytest.mark.integration
async def test_metas_set_up_check_is_answered_only_with_our_token(client: AsyncClient) -> None:
    ok = await client.get(
        HOOK, params={"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "42"}
    )
    assert (ok.status_code, ok.text) == (200, "42")
    for params in (
        {"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "42"},
        {"hub.mode": "unsubscribe", "hub.verify_token": VERIFY, "hub.challenge": "42"},
        {},
    ):
        refused = await client.get(HOOK, params=params)
        assert refused.status_code == 403, params


@pytest.mark.integration
async def test_an_unsigned_or_wrongly_signed_body_is_not_read(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    await connect(t, "simulated_instagram", "ig-hook-unsigned")
    bad = await post(client, ig_comment("ig-hook-unsigned", "17-1"), secret="not-ours")  # noqa: S106
    assert bad.status_code == 401
    none = await client.post(HOOK, content=body_of(ig_comment("ig-hook-unsigned", "17-1")))
    assert none.status_code == 401
    assert await notices(test_db, t) == []


@pytest.mark.integration
async def test_a_comment_is_kept_once_and_read_at_once(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    account = await connect(t, "simulated_instagram", "ig-hook-1")
    first = await post(client, ig_comment("ig-hook-1", "17-100"))
    assert first.status_code == 200, first.text
    assert first.json() == {"notices": 1, "new": 1, "unknown_accounts": 0}
    # Meta sends it again (it had no answer in time): a repeat changes nothing.
    again = await post(client, ig_comment("ig-hook-1", "17-100"))
    assert again.json() == {"notices": 1, "new": 0, "unknown_accounts": 0}
    (row,) = await notices(test_db, t)
    assert (row.integration_account_id, row.kind, row.ref, row.parent_ref) == (
        UUID(account["id"]),
        "comment",
        "17-100",
        "m-1",
    )
    assert (row.outcome, row.resource) == ("read", "post_comments")
    # The read starts from the outbox, once.
    (event,) = await events(test_db, t)
    assert event.entity_id == UUID(account["id"])
    assert event.data == {
        "notice_id": str(row.id),
        "resource": "post_comments",
        "day": "2026-12-29",
    }
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        (audited,) = list(
            await s.scalars(select(AuditEvent).where(AuditEvent.action == meta_webhooks.EVENT))
        )
    # Nothing the customer wrote is kept from the notice, nor audited.
    assert "Spiti" not in json.dumps(audited.data)
    assert audited.data["outcome"] == "read"


@pytest.mark.integration
async def test_a_message_is_kept_once_and_read_at_once_without_its_words(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    await connect(t, "simulated_facebook", "fb-hook-1")
    r = await post(
        client,
        messages(
            "page",
            "fb-hook-1",
            message("c-1", "fb-hook-1", "mid-a"),
            message("fb-hook-1", "c-1", "mid-b", is_echo=True),
        ),
    )
    assert r.json() == {"notices": 1, "new": 1, "unknown_accounts": 0}
    (row,) = await notices(test_db, t)
    assert (row.kind, row.outcome, row.resource, row.parent_ref) == (
        "message",
        "read",
        "messages",
        "c-1",
    )
    (event,) = await events(test_db, t)
    assert event.data["resource"] == "messages"


@pytest.mark.integration
async def test_each_organization_gets_only_the_notice_for_its_own_account(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    other = await team(client, test_db)
    mine = await connect(t, "simulated_instagram", "ig-hook-shared")
    theirs = await connect(other, "simulated_instagram", "ig-hook-shared")
    await connect(other, "simulated_instagram", "ig-hook-theirs-only")
    r = await post(client, ig_comment("ig-hook-shared", "17-200"))
    assert r.json() == {"notices": 1, "new": 2, "unknown_accounts": 0}
    r = await post(client, ig_comment("ig-hook-theirs-only", "17-201"))
    assert r.json()["new"] == 1
    assert [(n.integration_account_id, n.ref) for n in await notices(test_db, t)] == [
        (UUID(mine["id"]), "17-200")
    ]
    assert sorted(n.ref for n in await notices(test_db, other)) == ["17-200", "17-201"]
    assert UUID(theirs["id"]) in {n.integration_account_id for n in await notices(test_db, other)}


@pytest.mark.integration
async def test_an_account_nobody_connected_or_one_revoked_is_answered_and_dropped(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    r = await post(client, ig_comment("ig-nobody", "17-300"))
    assert (r.status_code, r.json()) == (200, {"notices": 1, "new": 0, "unknown_accounts": 1})
    account = await connect(t, "simulated_instagram", "ig-hook-revoked")
    assert (
        await t.call("owner", "POST", f"/integrations/{account['id']}/revoke", {})
    ).status_code == 200
    r = await post(client, ig_comment("ig-hook-revoked", "17-301"))
    assert r.json() == {"notices": 1, "new": 0, "unknown_accounts": 1}
    assert await notices(test_db, t) == []


# --- the read that follows -------------------------------------------------------------------


class FakeClient:
    def __init__(self) -> None:
        self.started: list[tuple[Any, Any, dict[str, Any]]] = []

    async def start_workflow(self, run: Any, request: Any, **options: Any) -> None:
        self.started.append((run, request, options))


async def test_the_relay_reads_the_day_before_the_change_and_its_day() -> None:
    fake = FakeClient()
    relay = Relay(cast(Any, None), cast(Client, fake), "q", 1000)
    org, brand, account = uuid7(), uuid7(), uuid7()
    event = OutboxEvent(
        id=uuid7(),
        organization_id=org,
        brand_id=brand,
        event_type=meta_webhooks.EVENT,
        entity_type="integration_account",
        entity_id=account,
        data={"notice_id": str(uuid7()), "resource": "post_comments", "day": "2026-12-29"},
        version=1,
    )
    await relay._start_notice_read(event)
    ((run, request, options),) = fake.started
    assert run == IntegrationSyncWorkflow.run
    assert (request.account_id, request.resource) == (account, "post_comments")
    assert (str(request.window_start), str(request.window_end)) == ("2026-12-28", "2026-12-29")
    assert options["id"] == f"{request.workflow_id}:notice:{event.id}"
