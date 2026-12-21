"""The LINE Official Account connector (pasted channel access token) passes the conformance
kit against its twin, never broadcasts twice for one publication, counts text as LINE does
and says plainly when the month's messages are used up."""

from dataclasses import replace

import pytest
from pydantic import SecretStr

from mos.connectors.line import LineConnector, retry_key, utf16_length
from mos.connectors.line.twin import TOKEN, USER_ID, LineTwin
from mos.connectors.sdk import (
    Account,
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    TransientError,
)
from mos.core.ids import uuid7
from tests.connector_conformance import approved, check_profile, check_publish, demo_account

COPY = {"text": "Monsoon fares to Goa"}


def account(token: str | None = TOKEN) -> Account:
    secret = SecretStr(token) if token is not None else None
    return replace(demo_account(USER_ID), access_token=secret)


async def test_line_passes_the_conformance_kit() -> None:
    c = LineConnector(LineTwin().client())
    check_profile(c)
    await check_publish(c, account())
    assert (await c.verify_connection(account())).ok


async def test_a_pasted_token_connects_the_official_account() -> None:
    grant = await LineConnector(LineTwin().client()).token_account({"token": TOKEN})
    assert grant.account.account_ref == USER_ID
    assert grant.account.display_name == "Aertrip"
    assert grant.secret.get_secret_value() == TOKEN


async def test_every_attempt_of_a_publication_carries_one_retry_key() -> None:
    twin = LineTwin()
    c = LineConnector(twin.client())
    publication = str(uuid7())
    first = approved(
        "content.publish", key="a", format="post", copy=COPY, publication_id=publication
    )
    again = replace(first, idempotency_key="b")
    assert retry_key(account(), first) == retry_key(account(), again)
    sent = await c.execute(account(), first)
    resent = await c.execute(account(), again)
    assert resent.platform_ref == sent.platform_ref
    assert len(twin.broadcasts) == 1
    assert (await c.verify_execution(account(), again, resent)).verified


def test_text_is_counted_in_utf16_code_units() -> None:
    assert utf16_length("Goa") == 3
    assert utf16_length("🍎") == 2


@pytest.mark.parametrize(
    ("status", "message", "error"),
    [
        (401, "Authentication failed", AuthExpiredError),
        (429, "Too many requests", RateLimitedError),
        (429, "You have reached your monthly limit.", PermanentError),
        (500, "error", TransientError),
        (400, "The request body has errors", PermanentError),
    ],
)
async def test_errors_map_to_the_contract(
    status: int, message: str, error: type[Exception]
) -> None:
    with pytest.raises(error):
        await LineConnector(LineTwin(status_code=status, message=message).client()).execute(
            account(), approved("content.publish", format="post", copy=COPY)
        )


async def test_long_text_and_pictures_are_refused_before_sending() -> None:
    twin = LineTwin()
    c = LineConnector(twin.client())
    with pytest.raises(PermanentError, match="5000"):
        await c.execute(
            account(), approved("content.publish", format="post", copy={"text": "🍎" * 2501})
        )
    with pytest.raises(PermanentError, match="text only"):
        await c.execute(
            account(), approved("content.publish", format="post", copy=COPY, media=[{"id": "1"}])
        )
    assert twin.requests == []
