"""The Mastodon connector (pasted token) passes the conformance kit against its twin, and
never calls a server that is not a public host."""

from dataclasses import replace

import httpx
import pytest
from pydantic import SecretStr

from mos.connectors.mastodon import MastodonConnector, idempotency_key
from mos.connectors.mastodon.twin import ACCESS_TOKEN, ACCOUNT_ID, HOST, MastodonTwin
from mos.connectors.public_host import PublicHost
from mos.connectors.sdk import (
    Account,
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    TransientError,
)
from tests.connector_conformance import approved, check_profile, check_publish, demo_account

REF = f"{HOST}:{ACCOUNT_ID}"


def account(token: str | None = ACCESS_TOKEN) -> Account:
    return replace(demo_account(REF), access_token=SecretStr(token) if token is not None else None)


def post(key: str = "pub-1", text: str = "Monsoon fares to Goa from 2,999") -> object:
    return approved("content.publish", key=key, format="post", copy={"text": text})


async def test_mastodon_passes_the_conformance_kit() -> None:
    twin = MastodonTwin()
    c = MastodonConnector(twin.host())
    check_profile(c)
    await check_publish(c, account())
    assert (await c.verify_connection(account())).ok


async def test_a_pasted_token_reaches_the_account_it_belongs_to() -> None:
    c = MastodonConnector(MastodonTwin().host())
    grant = await c.token_account({"server": f"https://{HOST}/", "token": ACCESS_TOKEN})
    assert grant.account.account_ref == REF
    assert grant.account.display_name == f"@brand@{HOST}"
    assert grant.secret.get_secret_value() == ACCESS_TOKEN
    with pytest.raises(AuthExpiredError):
        await c.token_account({"server": HOST, "token": "wrong-token-0123456789"})


async def test_a_post_is_public_text_with_our_idempotency_key() -> None:
    twin = MastodonTwin()
    c = MastodonConnector(twin.host())
    action = post()
    done = await c.execute(account(), action)  # type: ignore[arg-type]
    sent = twin.requests[-1]
    assert sent.headers["Idempotency-Key"] == idempotency_key(account(), action)  # type: ignore[arg-type]
    form = dict(httpx.QueryParams(sent.content.decode()))
    assert form == {"status": "Monsoon fares to Goa from 2,999", "visibility": "public"}
    assert twin.statuses[done.platform_ref or ""]["visibility"] == "public"


async def test_the_same_publication_sent_again_makes_no_second_post() -> None:
    twin = MastodonTwin()
    c = MastodonConnector(twin.host())
    first = approved(
        "content.publish", key="try-1", format="post", copy={"text": "Hi"}, publication_id="p-1"
    )
    second = approved(
        "content.publish", key="try-2", format="post", copy={"text": "Hi"}, publication_id="p-1"
    )
    a = await c.execute(account(), first)
    b = await c.execute(account(), second)
    assert a.platform_ref == b.platform_ref
    assert len(twin.statuses) == 1


@pytest.mark.parametrize(
    ("payload", "reason"),
    [
        ({"format": "post", "copy": {"text": ""}}, "empty"),
        ({"format": "post", "copy": {"text": "x" * 501}}, "500"),
        ({"format": "post", "copy": {"text": "Hi"}, "media": [{"id": "a"}]}, "text only"),
        ({"format": "story", "copy": {"text": "Hi"}}, "does not publish"),
    ],
)
async def test_what_mastodon_would_refuse_is_refused_before_sending(
    payload: dict[str, object], reason: str
) -> None:
    twin = MastodonTwin()
    c = MastodonConnector(twin.host())
    with pytest.raises(PermanentError, match=reason):
        await c.execute(account(), approved("content.publish", "refused", **payload))
    assert twin.requests == []


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, AuthExpiredError),
        (429, RateLimitedError),
        (503, TransientError),
        (403, PermanentError),
    ],
)
async def test_errors_map_to_the_contract(status: int, error: type[Exception]) -> None:
    twin = MastodonTwin(status_code=status)
    with pytest.raises(error):
        await MastodonConnector(twin.host()).execute(account(), post())  # type: ignore[arg-type]


async def test_no_token_means_sign_in_again() -> None:
    with pytest.raises(AuthExpiredError):
        await MastodonConnector(MastodonTwin().host()).execute(account(None), post())  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "address", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "::1", "::ffff:10.0.0.1"]
)
async def test_a_server_inside_our_network_is_never_called(address: str) -> None:
    called: list[httpx.Request] = []

    async def resolve(host: str, port: int) -> list[str]:
        return [address]

    def handle(request: httpx.Request) -> httpx.Response:
        called.append(request)
        return httpx.Response(200, json={})

    host = PublicHost(httpx.AsyncClient(transport=httpx.MockTransport(handle)), resolve)
    with pytest.raises(PermanentError, match="not a public server"):
        await MastodonConnector(host).token_account({"server": HOST, "token": ACCESS_TOKEN})
    assert called == []


@pytest.mark.parametrize(
    "server", ["10.0.0.5", "localhost", "social.example.org:8080", "user@social.example.org", "a/b"]
)
async def test_only_a_plain_server_name_is_taken(server: str) -> None:
    with pytest.raises(PermanentError):
        await MastodonConnector(MastodonTwin().host()).token_account(
            {"server": server, "token": ACCESS_TOKEN}
        )


async def test_the_call_goes_to_the_checked_address_with_the_name_for_tls() -> None:
    twin = MastodonTwin()
    await MastodonConnector(twin.host()).verify_connection(account())
    sent = twin.requests[-1]
    assert sent.url.host == "93.184.215.14"
    assert sent.headers["Host"] == HOST
    assert sent.extensions["sni_hostname"] == HOST
