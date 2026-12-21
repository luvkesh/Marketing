"""The Discord webhook connector (pasted link) passes the conformance kit against its twin,
never pings anyone, and never sends twice after a lost answer."""

import json
from dataclasses import replace

import pytest
from pydantic import SecretStr

from mos.connectors.discord import DiscordWebhookConnector
from mos.connectors.discord.twin import (
    CHANNEL_ID,
    GUILD_ID,
    WEBHOOK_ID,
    WEBHOOK_TOKEN,
    WEBHOOK_URL,
    DiscordTwin,
)
from mos.connectors.sdk import (
    Account,
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    TransientError,
)
from tests.connector_conformance import approved, check_profile, check_publish, demo_account

REF = f"{GUILD_ID}:{WEBHOOK_ID}"


def account(token: str | None = WEBHOOK_TOKEN) -> Account:
    return replace(demo_account(REF), access_token=SecretStr(token) if token is not None else None)


async def test_discord_passes_the_conformance_kit() -> None:
    c = DiscordWebhookConnector(DiscordTwin().client())
    check_profile(c)
    await check_publish(c, account())
    assert (await c.verify_connection(account())).ok


async def test_a_pasted_webhook_link_reaches_its_channel_and_keeps_only_the_token() -> None:
    c = DiscordWebhookConnector(DiscordTwin().client())
    grant = await c.token_account({"webhook": WEBHOOK_URL})
    assert grant.account.account_ref == REF
    assert grant.account.detail == f"channel {CHANNEL_ID}"
    assert grant.secret.get_secret_value() == WEBHOOK_TOKEN
    with pytest.raises(PermanentError):
        await c.token_account({"webhook": "https://evil.example/api/webhooks/1/2"})


async def test_a_post_waits_for_discord_and_mentions_nobody() -> None:
    twin = DiscordTwin()
    c = DiscordWebhookConnector(twin.client())
    text = "@everyone Monsoon fares to Goa from 2,999"
    done = await c.execute(
        account(), approved("content.publish", format="post", copy={"text": text})
    )
    sent = twin.requests[-1]
    assert sent.url.params["wait"] == "true"
    assert json.loads(sent.content)["allowed_mentions"] == {"parse": []}
    verified = await c.verify_execution(
        account(), approved("content.publish", format="post", copy={"text": text}), done
    )
    assert (
        verified.url == f"https://discord.com/channels/{GUILD_ID}/{CHANNEL_ID}/{done.platform_ref}"
    )


async def test_after_a_lost_answer_the_outcome_stays_unknown() -> None:
    c = DiscordWebhookConnector(DiscordTwin().client())
    found = await c.find_published(
        account(), approved("content.publish", format="post", copy={"text": "Hi"})
    )
    assert found is not None
    assert found.status == "unknown"
    assert found.platform_ref is None


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (404, AuthExpiredError),
        (429, RateLimitedError),
        (502, TransientError),
        (400, PermanentError),
    ],
)
async def test_errors_map_to_the_contract(status: int, error: type[Exception]) -> None:
    twin = DiscordTwin(status_code=status)
    with pytest.raises(error):
        await DiscordWebhookConnector(twin.client()).execute(
            account(), approved("content.publish", format="post", copy={"text": "Hi"})
        )


async def test_a_rate_limit_waits_as_long_as_discord_says() -> None:
    twin = DiscordTwin(status_code=429)
    with pytest.raises(RateLimitedError) as caught:
        await DiscordWebhookConnector(twin.client()).execute(
            account(), approved("content.publish", format="post", copy={"text": "Hi"})
        )
    assert caught.value.retry_after_seconds == 1.5


async def test_a_message_over_2000_characters_is_refused_before_sending() -> None:
    twin = DiscordTwin()
    with pytest.raises(PermanentError, match="2000"):
        await DiscordWebhookConnector(twin.client()).execute(
            account(), approved("content.publish", format="post", copy={"text": "x" * 2001})
        )
    assert twin.requests == []
