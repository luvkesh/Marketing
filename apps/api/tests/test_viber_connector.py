"""The Viber channel connector (pasted channel token) passes the conformance kit against its
twin, posts as the channel's super admin once the webhook is set, and never sends twice
after a lost answer."""

import json
from dataclasses import replace

import pytest
from pydantic import SecretStr

from mos.connectors.sdk import (
    Account,
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
)
from mos.connectors.viber import ViberConnector
from mos.connectors.viber.twin import CHANNEL_ID, HOOK, SUPER_ADMIN, TOKEN, ViberTwin
from tests.connector_conformance import approved, check_profile, check_publish, demo_account

COPY = {"text": "Monsoon fares to Goa"}


def account(token: str | None = TOKEN) -> Account:
    secret = SecretStr(token) if token is not None else None
    return replace(demo_account(CHANNEL_ID), access_token=secret)


def connector(twin: ViberTwin) -> ViberConnector:
    return ViberConnector(twin.client(), hook=HOOK)


async def test_viber_passes_the_conformance_kit() -> None:
    c = connector(ViberTwin())
    check_profile(c)
    await check_publish(c, account())
    assert (await c.verify_connection(account())).ok


async def test_a_pasted_token_connects_the_channel() -> None:
    grant = await connector(ViberTwin()).token_account({"token": TOKEN})
    assert grant.account.account_ref == CHANNEL_ID
    assert grant.account.display_name == "Aertrip"
    assert grant.secret.get_secret_value() == TOKEN
    with pytest.raises(PermanentError, match="super admin"):
        await connector(ViberTwin(members=[{"id": "a=", "role": "admin"}])).token_account(
            {"token": TOKEN}
        )


async def test_a_post_sets_the_webhook_then_goes_out_as_the_super_admin() -> None:
    twin = ViberTwin()
    done = await connector(twin).execute(
        account(), approved("content.publish", format="post", copy=COPY)
    )
    assert twin.webhook == HOOK
    sent = json.loads(twin.requests[-1].content)
    assert sent["from"] == SUPER_ADMIN
    assert sent["type"] == "text"
    assert twin.posts[int(str(done.platform_ref))] == COPY["text"]


@pytest.mark.parametrize(
    ("status", "error"),
    [(2, AuthExpiredError), (12, RateLimitedError), (7, PermanentError), (3, PermanentError)],
)
async def test_viber_statuses_map_to_the_contract(status: int, error: type[Exception]) -> None:
    with pytest.raises(error):
        await connector(ViberTwin(status=status)).execute(
            account(), approved("content.publish", format="post", copy=COPY)
        )


async def test_long_text_and_pictures_are_refused_before_sending() -> None:
    twin = ViberTwin()
    c = connector(twin)
    with pytest.raises(PermanentError, match="7000"):
        await c.execute(
            account(), approved("content.publish", format="post", copy={"text": "x" * 7001})
        )
    with pytest.raises(PermanentError, match="text only"):
        await c.execute(
            account(), approved("content.publish", format="post", copy=COPY, media=[{"id": "1"}])
        )
    assert twin.requests == []
