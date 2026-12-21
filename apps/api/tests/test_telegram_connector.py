"""The Telegram channel connector (pasted bot token) passes the conformance kit against its
twin, connects only a channel its bot may post in, never sends twice after a lost answer
and keeps the token out of errors."""

import json
from dataclasses import replace

import httpx
import pytest
from pydantic import SecretStr

from mos.connectors.sdk import (
    Account,
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    TransientError,
)
from mos.connectors.telegram import TelegramConnector, post_url
from mos.connectors.telegram.twin import BOT_TOKEN, CHANNEL, CHANNEL_ID, TelegramTwin
from tests.connector_conformance import approved, check_profile, check_publish, demo_account

COPY = {"text": "Monsoon fares to Goa"}


def account(token: str | None = BOT_TOKEN) -> Account:
    secret = SecretStr(token) if token is not None else None
    return replace(demo_account(str(CHANNEL_ID)), access_token=secret)


async def test_telegram_passes_the_conformance_kit() -> None:
    c = TelegramConnector(TelegramTwin().client())
    check_profile(c)
    await check_publish(c, account())
    assert (await c.verify_connection(account())).ok


async def test_a_pasted_token_connects_the_channel_by_its_id() -> None:
    c = TelegramConnector(TelegramTwin().client())
    grant = await c.token_account({"channel": "https://t.me/aertriptwin", "bot_token": BOT_TOKEN})
    assert grant.account.account_ref == str(CHANNEL_ID)
    assert grant.account.display_name == CHANNEL
    assert grant.account.detail == "posts as @twin_bot"
    assert grant.secret.get_secret_value() == BOT_TOKEN


@pytest.mark.parametrize(
    "twin",
    [
        TelegramTwin(bot_rights={"status": "member"}),
        TelegramTwin(bot_rights={"status": "administrator", "can_post_messages": False}),
        TelegramTwin(chat_type="supergroup"),
    ],
)
async def test_only_a_channel_the_bot_may_post_in_connects(twin: TelegramTwin) -> None:
    with pytest.raises(PermanentError):
        await TelegramConnector(twin.client()).token_account(
            {"channel": CHANNEL, "bot_token": BOT_TOKEN}
        )


async def test_posts_are_verified_by_telegrams_answer_with_their_link() -> None:
    twin = TelegramTwin()
    c = TelegramConnector(twin.client())
    publish = approved("content.publish", format="post", copy=COPY)
    done = await c.execute(account(), publish)
    sent = json.loads(twin.requests[-1].content)
    assert sent == {"chat_id": CHANNEL_ID, "text": "Monsoon fares to Goa"}
    verified = await c.verify_execution(account(), publish, done)
    assert verified.verified
    assert verified.url == f"https://t.me/aertriptwin/{done.platform_ref}"
    assert post_url({"id": CHANNEL_ID}, "5") == "https://t.me/c/1987654321/5"
    found = await c.find_published(account(), publish)
    assert found is not None
    assert found.status == "unknown"


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, AuthExpiredError),
        (403, AuthExpiredError),
        (429, RateLimitedError),
        (502, TransientError),
        (400, PermanentError),
    ],
)
async def test_errors_map_to_the_contract(status: int, error: type[Exception]) -> None:
    with pytest.raises(error):
        await TelegramConnector(TelegramTwin(status_code=status).client()).execute(
            account(), approved("content.publish", format="post", copy=COPY)
        )


async def test_a_rate_limit_waits_as_long_as_telegram_says() -> None:
    with pytest.raises(RateLimitedError) as caught:
        await TelegramConnector(TelegramTwin(status_code=429).client()).execute(
            account(), approved("content.publish", format="post", copy=COPY)
        )
    assert caught.value.retry_after_seconds == 7


async def test_a_network_error_never_carries_the_token() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    c = TelegramConnector(httpx.AsyncClient(transport=httpx.MockTransport(refuse)))
    with pytest.raises(TransientError) as caught:
        await c.execute(account(), approved("content.publish", format="post", copy=COPY))
    assert BOT_TOKEN not in repr(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__


async def test_long_text_and_pictures_are_refused_before_sending() -> None:
    twin = TelegramTwin()
    c = TelegramConnector(twin.client())
    with pytest.raises(PermanentError, match="4096"):
        await c.execute(
            account(), approved("content.publish", format="post", copy={"text": "x" * 4097})
        )
    with pytest.raises(PermanentError, match="text only"):
        await c.execute(
            account(), approved("content.publish", format="post", copy=COPY, media=[{"id": "1"}])
        )
    assert twin.requests == []
