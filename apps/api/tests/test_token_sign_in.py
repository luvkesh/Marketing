"""Connecting a platform with a pasted token (mos.integrations.token_sign_in): checked with
the platform, sealed as an ``api_token``, connected through the Action Gateway, never
returned or audited, and invisible to other organizations."""

import json
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient, Response
from pydantic import SecretStr
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.connectors import registry
from mos.connectors.discord import DiscordWebhookConnector
from mos.connectors.discord.twin import (
    GUILD_ID,
    WEBHOOK_ID,
    WEBHOOK_TOKEN,
    WEBHOOK_URL,
    DiscordTwin,
)
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.integrations.credentials import access_token, worker_access
from mos.integrations.models import IntegrationAccount, IntegrationSignIn
from mos.vault import service as vault
from mos.vault.keys import build_opener
from mos.vault.models import IntegrationCredential
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client
from tests.test_api_governance import Org
from tests.test_api_integrations import make_org

pytestmark = pytest.mark.integration

SETTINGS = Settings(environment="ci")


@dataclass
class Discord:
    twin: DiscordTwin
    connector: DiscordWebhookConnector


@pytest.fixture
def discord(monkeypatch: pytest.MonkeyPatch) -> Discord:
    twin = DiscordTwin()
    connector = DiscordWebhookConnector(twin.client())
    monkeypatch.setitem(registry.connectors(), "discord", connector)
    return Discord(twin, connector)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, settings=SETTINGS):
        yield c


def _url(org: Org) -> str:
    return f"{org.base}/brands/{org.brand_id}/integrations/tokens"


async def _paste(
    client: AsyncClient, org: Org, fields: Mapping[str, str], sub: str | None = None
) -> Response:
    return await client.post(
        _url(org),
        json={"platform": "discord", "fields": dict(fields)},
        headers=auth(sub or org.owner),
    )


def _ctx(org: Org) -> OrgContext:
    return OrgContext(org.org_id, "user", org.owner_id, user_id=org.owner_id)


async def test_a_pasted_webhook_connects_the_channel_and_is_sealed(
    client: AsyncClient, test_db: DbHandles, discord: Discord
) -> None:
    org = await make_org(client)
    r = await _paste(client, org, {"webhook": WEBHOOK_URL})
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["platform"], body["channel"], body["status"]) == (
        "discord",
        "discord",
        "connected",
    )
    assert body["account_ref"] == f"{GUILD_ID}:{WEBHOOK_ID}"
    assert body["data_realm"] == "live"
    assert WEBHOOK_TOKEN not in r.text

    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        account = await s.scalar(select(IntegrationAccount))
        assert account is not None
        assert account.credential_id is not None
        credential = await s.get(IntegrationCredential, account.credential_id)
        assert credential is not None
        assert (credential.kind, credential.provider) == ("api_token", "discord")
        assert credential.expires_at is None
        assert not credential.has_refresh_token
        opened = await vault.reveal(s, _ctx(org), build_opener(SETTINGS), credential.id)
        assert opened.access_token.get_secret_value() == WEBHOOK_TOKEN
        sign_in = await s.scalar(select(IntegrationSignIn))
        assert sign_in is not None
        assert (sign_in.status, sign_in.provider, sign_in.credential_id) == (
            "signed_in",
            "discord",
            credential.id,
        )
        request = await s.scalar(
            select(ActionRequest).where(ActionRequest.action_type == "integration.connect")
        )
        assert request is not None
        assert request.payload["sign_in_id"] == str(sign_in.id)
        events = list(await s.scalars(select(AuditEvent).order_by(AuditEvent.seq)))
    actions = [e.action for e in events]
    assert "integration.token_pasted" in actions
    assert "integration.connected" in actions
    for event in events:
        assert WEBHOOK_TOKEN not in json.dumps(event.data)


async def test_pasting_the_same_webhook_again_reconnects_with_the_new_token(
    client: AsyncClient, test_db: DbHandles, discord: Discord
) -> None:
    org = await make_org(client)
    first = await _paste(client, org, {"webhook": WEBHOOK_URL})
    again = await _paste(client, org, {"webhook": WEBHOOK_URL})
    assert first.status_code == 201
    assert again.status_code in (200, 201), again.text
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        accounts = list(await s.scalars(select(IntegrationAccount)))
        credentials = list(await s.scalars(select(IntegrationCredential)))
    assert len(accounts) == 1
    # The first token was replaced, not left behind.
    assert [c.id for c in credentials] == [accounts[0].credential_id]


async def test_a_refused_token_stores_nothing(
    client: AsyncClient, test_db: DbHandles, discord: Discord
) -> None:
    org = await make_org(client)
    discord.twin.status_code = 401
    r = await _paste(client, org, {"webhook": WEBHOOK_URL})
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "token_refused"
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        assert list(await s.scalars(select(IntegrationCredential))) == []
        assert list(await s.scalars(select(IntegrationAccount))) == []


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"webhook": "https://evil.example/api/webhooks/1/2"}, "fields_invalid"),
        ({}, "fields_invalid"),
        ({"webhook": WEBHOOK_URL, "extra": "x"}, "unknown_fields"),
    ],
)
async def test_fields_are_checked_before_calling_the_platform(
    client: AsyncClient, discord: Discord, fields: dict[str, str], code: str
) -> None:
    org = await make_org(client)
    r = await _paste(client, org, fields)
    assert r.status_code == 422, r.text
    assert r.json()["code"] == code
    assert discord.twin.requests == []
    assert "evil" not in r.text


async def test_a_platform_without_token_sign_in_is_refused(client: AsyncClient) -> None:
    org = await make_org(client)
    r = await client.post(
        _url(org), json={"platform": "ga4", "fields": {}}, headers=auth(org.owner)
    )
    assert r.status_code == 422
    assert r.json()["code"] == "no_token_sign_in"


async def test_only_people_who_manage_integrations_can_paste_a_token(
    client: AsyncClient, test_db: DbHandles, discord: Discord
) -> None:
    org = await make_org(client)
    viewer, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer")
    r = await _paste(client, org, {"webhook": WEBHOOK_URL}, sub=viewer)
    assert r.status_code == 403
    assert discord.twin.requests == []


async def test_another_organization_cannot_paste_into_this_brand_or_see_its_account(
    client: AsyncClient, test_db: DbHandles, discord: Discord
) -> None:
    org = await make_org(client)
    other = await make_org(client)
    r = await client.post(
        _url(org),
        json={"platform": "discord", "fields": {"webhook": WEBHOOK_URL}},
        headers=auth(other.owner),
    )
    assert r.status_code in (403, 404)
    assert (await _paste(client, org, {"webhook": WEBHOOK_URL})).status_code == 201
    seen = await client.get(
        f"{other.base}/brands/{other.brand_id}/integrations", headers=auth(other.owner)
    )
    assert seen.json() == []
    async with tenant_session(_ctx(other), test_db.app_maker) as s:
        assert list(await s.scalars(select(IntegrationCredential))) == []


async def test_the_connector_list_says_what_to_paste(client: AsyncClient) -> None:
    org = await make_org(client)
    r = await client.get(f"{org.base}/connectors", headers=auth(org.owner))
    by_platform = {c["platform"]: c for c in r.json()}
    mastodon = by_platform["mastodon"]
    assert mastodon["connectable"] is True
    assert mastodon["sign_in"] is None
    assert [f["key"] for f in mastodon["token_sign_in"]["fields"]] == ["server", "token"]
    assert [f["secret"] for f in mastodon["token_sign_in"]["fields"]] == [False, True]
    assert by_platform["discord"]["token_sign_in"]["how_to"].startswith("https://")
    assert by_platform["ga4"]["token_sign_in"] is None


async def test_the_worker_opens_the_pasted_token_for_one_call(
    client: AsyncClient, test_db: DbHandles, discord: Discord
) -> None:
    org = await make_org(client)
    assert (await _paste(client, org, {"webhook": WEBHOOK_URL})).status_code == 201
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        row = await s.scalar(select(IntegrationAccount))
        assert row is not None
        token = await access_token(
            s, _ctx(org), worker_access(SETTINGS), row, "discord", datetime.now(UTC)
        )
    assert token == SecretStr(WEBHOOK_TOKEN)
    assert discord.connector.profile.credential_provider == "discord"
