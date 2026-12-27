"""Public link addresses under the request limit (bug t2-9): over it, opens and clicks are
not counted but visitors are still sent on, and guessing short codes is refused."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from mos.api.http_security import public_key, within_request_limit
from mos.connectors.ratelimit import BucketSpec, RateLimiter
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import team
from tests.test_payment_links import link as pay_link
from tests.test_payment_links import page_token, with_payee
from tests.test_tracked_links import api_path
from tests.test_tracked_links import link as tracked_link


class _PublicFull(RateLimiter):
    """Every public bucket is empty; signed-in buckets are not limited."""

    def __init__(self) -> None:
        self.keys: list[str] = []

    async def try_acquire(
        self, platform: str, account_ref: str, spec: BucketSpec, cost: int = 1
    ) -> float:
        self.keys.append(account_ref)
        return 5.0 if account_ref.startswith("pub:") else 0.0


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


def full(client: AsyncClient) -> _PublicFull:
    transport = client._transport
    assert isinstance(transport, ASGITransport)
    limiter = _PublicFull()
    transport.app.state.rate_limiter = limiter  # type: ignore[attr-defined]
    return limiter


async def test_the_public_buckets_are_digests_per_address() -> None:
    assert public_key("go", "a") != public_key("opened", "a")
    key = public_key("go", "01a2a840-25cf-7000-8000-000000000001")
    assert key.startswith("pub:")
    assert "01a2a840" not in key
    assert await within_request_limit(_PublicFull(), "pub:x", per_minute=60, burst=5) is False
    assert await within_request_limit(_PublicFull(), "pub:x", per_minute=0, burst=5) is True


@pytest.mark.integration
async def test_over_the_limit_clicks_lead_on_uncounted_and_guesses_are_refused(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    made: dict[str, Any] = await t.made("marketer", "POST", "/tracked-links", tracked_link())
    go = api_path(made["go_url"])
    unknown = go[:-2] + ("AA" if not go.endswith("AA") else "BB")
    assert (await client.post(unknown)).status_code == 404
    assert (await client.post(go)).status_code == 200

    limiter = full(client)
    for _ in range(3):
        followed = await client.post(go)
        assert (followed.status_code, followed.json()["url"]) == (200, made["destination"])
    guessed = await client.post(unknown)
    assert (guessed.status_code, guessed.json()["code"]) == (429, "rate_limited")
    assert all(k.startswith("pub:") for k in limiter.keys)
    shown = await t.made("viewer", "GET", f"/tracked-links/{made['id']}", None)
    assert shown["clicks"] == 1


@pytest.mark.integration
async def test_over_the_limit_page_opens_are_not_counted(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await with_payee(client, test_db)
    made = await t.made("marketer", "POST", "/payment-links", pay_link(amount_minor=10_000))
    token = page_token(t, made)
    assert (await client.post(f"/api/v1/pay/{token}/opened")).status_code == 204
    full(client)
    for _ in range(3):
        assert (await client.post(f"/api/v1/pay/{token}/opened")).status_code == 204
    assert (await t.made("viewer", "GET", f"/payment-links/{made['id']}", None))["opens"] == 1
