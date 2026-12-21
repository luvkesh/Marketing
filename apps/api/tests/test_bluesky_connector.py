"""The Bluesky connector (pasted app password) passes the conformance kit against its
twin, names its own record so a repeated send never makes a second post, and makes links
clickable."""

import json
from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import SecretStr

from mos.connectors.bluesky import (
    TID,
    BlueskyConnector,
    link_facets,
    record_key,
    tid,
)
from mos.connectors.bluesky.twin import APP_PASSWORD, DID, HANDLE, BlueskyTwin
from mos.connectors.sdk import (
    Account,
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    TransientError,
)
from mos.core.ids import uuid7
from tests.connector_conformance import approved, check_profile, check_publish, demo_account


def account(password: str | None = APP_PASSWORD) -> Account:
    secret = SecretStr(password) if password is not None else None
    return replace(demo_account(DID), access_token=secret)


async def test_bluesky_passes_the_conformance_kit() -> None:
    c = BlueskyConnector(BlueskyTwin().client())
    check_profile(c)
    await check_publish(c, account())
    assert (await c.verify_connection(account())).ok


async def test_a_pasted_app_password_connects_the_account_by_its_did() -> None:
    c = BlueskyConnector(BlueskyTwin().client())
    grant = await c.token_account({"handle": f"@{HANDLE.upper()}", "app_password": APP_PASSWORD})
    assert grant.account.account_ref == DID
    assert grant.account.display_name == f"@{HANDLE}"
    assert grant.secret.get_secret_value() == APP_PASSWORD
    with pytest.raises(AuthExpiredError):
        await c.token_account({"handle": HANDLE, "app_password": "wxyz-wxyz-wxyz-wxyz"})


async def test_no_answer_from_bluesky_is_a_transient_error_not_a_crash() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    c = BlueskyConnector(httpx.AsyncClient(transport=httpx.MockTransport(down)))
    with pytest.raises(TransientError, match="could not be reached"):
        await c.token_account({"handle": HANDLE, "app_password": APP_PASSWORD})
    with pytest.raises(TransientError):
        await c.execute(
            account(), approved("content.publish", format="post", copy={"text": "Hello"})
        )


def test_record_keys_are_tids_made_from_the_publication() -> None:
    assert tid(0) == "2222222222222"
    publication = str(uuid7())
    publish = approved("content.publish", key="a", publication_id=publication)
    again = approved("content.publish", key="b", publication_id=publication)
    key = record_key(account(), publish)
    assert TID.fullmatch(key)
    # Another attempt of the same publication names the same record; another account doesn't.
    assert record_key(account(), again) == key
    assert record_key(replace(account(), account_ref="did:plc:other"), publish) != key
    # Its time is the publication's, to the millisecond.
    value = 0
    for ch in key:
        value = value * 32 + "234567abcdefghijklmnopqrstuvwxyz".index(ch)
    micros = value >> 10
    made = datetime.fromtimestamp(micros / 1_000_000, UTC)
    assert abs((datetime.now(UTC) - made).total_seconds()) < 60


async def test_a_send_repeated_after_a_lost_answer_returns_the_first_post() -> None:
    twin = BlueskyTwin()
    c = BlueskyConnector(twin.client())
    publish = approved(
        "content.publish", format="post", copy={"text": "Hi"}, publication_id=str(uuid7())
    )
    first = await c.execute(account(), publish)
    again = await c.execute(account(), replace(publish, idempotency_key="attempt-2"))
    assert again.status == "succeeded"
    assert again.platform_ref == first.platform_ref
    assert len(twin.records) == 1
    found = await c.find_published(account(), publish)
    assert found is not None
    assert found.platform_ref == first.platform_ref


async def test_links_are_clickable_by_their_utf8_byte_offsets() -> None:
    text = "Goa ₹2,999 → https://aertrip.com/goa. Book now"
    [facet] = link_facets(text)
    start = len("Goa ₹2,999 → ".encode())
    assert facet["index"] == {
        "byteStart": start,
        "byteEnd": start + len(b"https://aertrip.com/goa"),
    }
    twin = BlueskyTwin()
    c = BlueskyConnector(twin.client())
    done = await c.execute(
        account(), approved("content.publish", format="post", copy={"text": text})
    )
    record = twin.records[str(done.platform_ref)]
    assert record["facets"] == [facet]
    assert record["$type"] == "app.bsky.feed.post"
    assert json.loads(twin.requests[0].content)["identifier"] == DID


async def test_the_password_belongs_to_the_connected_account() -> None:
    c = BlueskyConnector(BlueskyTwin().client())
    with pytest.raises(AuthExpiredError):
        await c.execute(
            account(None), approved("content.publish", format="post", copy={"text": "Hi"})
        )
    with pytest.raises(PermanentError):
        await c.execute(
            replace(account(), account_ref="not-a-did"),
            approved("content.publish", format="post", copy={"text": "Hi"}),
        )


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, AuthExpiredError),
        (429, RateLimitedError),
        (502, TransientError),
        (400, PermanentError),
    ],
)
async def test_errors_map_to_the_contract(status: int, error: type[Exception]) -> None:
    twin = BlueskyTwin(status_code=status)
    with pytest.raises(error):
        await BlueskyConnector(twin.client()).execute(
            account(), approved("content.publish", format="post", copy={"text": "Hi"})
        )


async def test_text_over_300_characters_or_with_pictures_is_refused_before_sending() -> None:
    twin = BlueskyTwin()
    c = BlueskyConnector(twin.client())
    with pytest.raises(PermanentError, match="300"):
        await c.execute(
            account(), approved("content.publish", format="post", copy={"text": "x" * 301})
        )
    with pytest.raises(PermanentError, match="text only"):
        await c.execute(
            account(),
            approved("content.publish", format="post", copy={"text": "Hi"}, media=[{"id": "1"}]),
        )
    assert twin.requests == []
