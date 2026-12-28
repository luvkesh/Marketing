"""A suspended or deleted organization's public addresses stop answering (security round,
finding pub #3): payment pages, their QR codes and open counter, tracked links, short
addresses and the link page all answer 404 like an unknown address, send nobody on and
count nothing."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.paylinks import tokens
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_payment_links import link as pay_link
from tests.test_payment_links import page_token, with_payee
from tests.test_tracked_links import api_path, long_token
from tests.test_tracked_links import link as tracked_link

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def _set_status(test_db: DbHandles, org_id: str, status: str) -> None:
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organization SET status = :s WHERE id = :o"), {"s": status, "o": org_id}
        )


async def _counted(test_db: DbHandles, org_id: str) -> tuple[int, int]:
    """(page opens, link clicks) of the organization, read as the owner."""
    async with test_db.owner_engine.begin() as conn:
        opens = await conn.scalar(
            text(
                "SELECT coalesce(sum(opens), 0) FROM payment_link_open_day "
                "WHERE organization_id = :o"
            ),
            {"o": org_id},
        )
        clicks = await conn.scalar(
            text(
                "SELECT coalesce(sum(clicks), 0) FROM tracked_link_click_day "
                "WHERE organization_id = :o"
            ),
            {"o": org_id},
        )
    return int(opens), int(clicks)


@pytest.mark.parametrize("status", ["suspended", "deleted"])
async def test_an_inactive_organization_s_public_addresses_answer_like_unknown_ones(
    client: AsyncClient, test_db: DbHandles, status: str
) -> None:
    t = await with_payee(client, test_db)
    pay: dict[str, Any] = await t.made(
        "marketer", "POST", "/payment-links", pay_link(amount_minor=50_000)
    )
    go_link: dict[str, Any] = await t.made(
        "marketer", "POST", "/tracked-links", tracked_link(on_bio=True)
    )
    page = await t.made("viewer", "GET", "/link-page", None)
    token = page_token(t, pay)
    long_go = f"/api/v1/pay/go/{long_token(t, go_link['id'], tokens.GO_PURPOSE)}"
    bio = f"/api/v1/pay/links/{long_token(t, t.brand, tokens.BIO_PURPOSE)}"
    wall = f"/api/v1/pay/love/{long_token(t, t.brand, tokens.WALL_PURPOSE)}"
    pay_short = api_path(pay["page_url"])
    go_short = api_path(go_link["go_url"])
    bio_short = api_path(page["url"])

    # While the organization is active every address answers.
    assert (await client.get(f"/api/v1/pay/{token}")).status_code == 200
    assert (await client.get(f"/api/v1/pay/{token}/qr")).status_code == 200
    assert (await client.post(f"/api/v1/pay/{token}/opened")).status_code == 204
    assert (await client.post(long_go)).status_code == 200
    assert (await client.get(bio)).status_code == 200
    assert (await client.get(wall)).status_code == 200
    for short in (pay_short, go_short, bio_short):
        assert (await client.post(short)).status_code == 200
    before = await _counted(test_db, t.org)
    assert before == (1, 2)

    await _set_status(test_db, t.org, status)
    answers = [
        await client.get(f"/api/v1/pay/{token}"),
        await client.get(f"/api/v1/pay/{token}/qr"),
        await client.post(f"/api/v1/pay/{token}/opened"),
        await client.post(long_go),
        await client.post(f"{long_go}?count=false"),
        await client.get(bio),
        await client.get(wall),
        await client.post(pay_short),
        await client.post(go_short),
        await client.post(bio_short),
    ]
    for answer in answers:
        assert answer.status_code == 404, (answer.request.url, answer.text)
        assert answer.json()["code"] == "not_found"
        assert "hillstays" not in answer.text.lower()
    # Nothing was counted and nobody was sent on.
    assert await _counted(test_db, t.org) == before

    # Lifting the suspension brings the addresses back.
    await _set_status(test_db, t.org, "active")
    assert (await client.get(f"/api/v1/pay/{token}")).status_code == 200
    assert (await client.post(go_short)).status_code == 200
