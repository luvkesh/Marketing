"""Tracked UPI payment links and QR codes (backlog EP.1)."""

from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.config import get_settings
from mos.core.db import OrgContext, tenant_session
from mos.paylinks import qr, service, tokens, upi
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_campaigns import YEAR


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


PAYEE = {"upi_id": "Hillstays@OkAxis", "payee_name": "Hill  Stays", "merchant": False}


def link(**fields: Any) -> dict[str, Any]:
    return {"name": "Diwali poster, shop window", "placement": "poster", **fields}


async def listed(t: Team, who: str = "viewer", query: str = "") -> list[dict[str, Any]]:
    r = await t.call(who, "GET", f"/payment-links{query}")
    assert r.status_code == 200, r.text
    out: list[dict[str, Any]] = r.json()
    return out


async def with_payee(client: AsyncClient, test_db: DbHandles, **fields: Any) -> Team:
    t = await team(client, test_db)
    r = await t.call("owner", "PUT", "/payment-payee", {**PAYEE, **fields})
    assert r.status_code == 200, r.text
    return t


def test_a_upi_address_carries_only_what_the_specification_names() -> None:
    made = upi.uri(
        payee_upi_id="hillstays@okaxis",
        payee_name="Hill Stays & Co",
        code="ABCD2345",
        amount_minor=125_050,
        note="Diwali offer",
        merchant=False,
    )
    assert made == (
        "upi://pay?pa=hillstays@okaxis&pn=Hill%20Stays%20%26%20Co"
        "&tn=ABCD2345%20Diwali%20offer&am=1250.50&cu=INR"
    )
    # A merchant UPI ID also gets the code as the transaction reference; without an amount
    # the payer types it.
    open_amount = upi.uri(
        payee_upi_id="shop@ybl",
        payee_name="Shop",
        code="ABCD2345",
        amount_minor=None,
        note=None,
        merchant=True,
    )
    assert dict(parse_qsl(urlsplit(open_amount).query)) == {
        "pa": "shop@ybl",
        "pn": "Shop",
        "tr": "ABCD2345",
        "tn": "ABCD2345",
        "cu": "INR",
    }
    assert (upi.amount(100), upi.amount(105), upi.amount(100_000_00)) == (
        "1.00",
        "1.05",
        "100000.00",
    )


@pytest.mark.parametrize("bad", ["", "no-at-sign", "two@@bank", "name@", "@bank", "a b@bank"])
def test_a_upi_id_that_is_not_one_is_refused(bad: str) -> None:
    with pytest.raises(upi.UpiError):
        upi.upi_id(bad)


def test_an_amount_out_of_range_is_refused() -> None:
    for bad in (0, 99, upi.MAX_AMOUNT_MINOR + 1, True):
        with pytest.raises(upi.UpiError):
            upi.amount(bad)


def test_a_token_names_its_link_and_a_changed_one_is_refused() -> None:
    key, org, made = b"k" * 32, uuid4(), uuid4()
    value = tokens.token(key, org, made)
    assert len(value) == tokens.LENGTH
    assert tokens.read(key, value) == (org, made)
    assert tokens.read(b"x" * 32, value) is None
    assert tokens.read(key, value[:-1] + ("A" if value[-1] != "A" else "B")) is None
    assert tokens.read(key, "short") is None
    assert tokens.read(key, "!" * tokens.LENGTH) is None


def test_a_qr_code_is_an_image_of_the_text() -> None:
    svg = qr.image("upi://pay?pa=a@b&pn=A&cu=INR", "svg")
    assert svg.startswith(b"<svg")
    assert b"<path" in svg
    png = qr.image("upi://pay?pa=a@b&pn=A&cu=INR", "png")
    assert png.startswith(b"\x89PNG")


async def test_only_an_owner_names_where_payments_go_and_changes_are_audited(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    assert (await t.call("viewer", "GET", "/payment-payee")).json() is None
    for who in ("marketer", "approver", "viewer"):
        assert (await t.call(who, "PUT", "/payment-payee", PAYEE)).status_code == 403
    bad = await t.call("owner", "PUT", "/payment-payee", {**PAYEE, "upi_id": "not a upi id"})
    assert (bad.status_code, bad.json()["code"]) == (422, "invalid_upi_id")

    first = await t.made("owner", "PUT", "/payment-payee", PAYEE)
    assert (first["upi_id"], first["payee_name"]) == ("hillstays@okaxis", "Hill Stays")
    # The same again changes nothing, and is not audited again.
    await t.made("owner", "PUT", "/payment-payee", PAYEE)
    changed = await t.made("owner", "PUT", "/payment-payee", {**PAYEE, "upi_id": "hill@ybl"})
    assert changed["upi_id"] == "hill@ybl"
    assert (await t.made("viewer", "GET", "/payment-payee", None))["upi_id"] == "hill@ybl"

    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        events = list(
            await s.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "payment_payee.set")
                .order_by(AuditEvent.seq)
            )
        )
    assert [(e.data["previous_upi_id"], e.data["upi_id"]) for e in events] == [
        (None, "hillstays@okaxis"),
        ("hillstays@okaxis", "hill@ybl"),
    ]


async def test_a_link_needs_a_payee_and_gets_a_code_a_page_and_an_address(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    early = await t.call("marketer", "POST", "/payment-links", link())
    assert (early.status_code, early.json()["code"]) == (409, "payee_required")
    await t.made("owner", "PUT", "/payment-payee", PAYEE)
    assert (await t.call("viewer", "POST", "/payment-links", link())).status_code == 403
    unknown = await t.call("marketer", "POST", "/payment-links", link(campaign_id=str(uuid4())))
    assert (unknown.status_code, unknown.json()["code"]) == (422, "unknown_campaign")
    for bad in ({"amount_minor": 99}, {"placement": "billboard"}, {"name": " "}, {"x": 1}):
        assert (await t.call("marketer", "POST", "/payment-links", link(**bad))).status_code == 422

    made = await t.made(
        "marketer", "POST", "/payment-links", link(amount_minor=49_900, note="Diwali  offer")
    )
    code = made["code"]
    assert len(code) == 8
    assert set(code) <= set(service.ALPHABET)
    assert (made["status"], made["currency"], made["opens"]) == ("active", "INR", 0)
    assert made["payee_current"] is True
    assert made["upi_uri"] == (
        f"upi://pay?pa=hillstays@okaxis&pn=Hill%20Stays&tn={code}%20Diwali%20offer&am=499.00&cu=INR"
    )
    key = get_settings().payment_link_token_key
    base, token = made["page_url"].rsplit("/", 1)
    assert base == "http://localhost:3000/pay"
    assert tokens.read(key, token) == (UUID(t.org), UUID(made["id"]))

    campaign = await t.made(
        "marketer",
        "POST",
        "/campaigns",
        {"name": "Diwali", "campaign_type": "seasonal", **YEAR},
    )
    other = await t.made(
        "marketer", "POST", "/payment-links", link(name="Bio link", campaign_id=campaign["id"])
    )
    assert other["campaign_id"] == campaign["id"]
    assert other["code"] != code
    assert other["amount_minor"] is None
    assert [r["id"] for r in await listed(t)] == [other["id"], made["id"]]
    assert (await t.made("viewer", "GET", f"/payment-links/{made['id']}", None))["code"] == code
    assert (await t.call("viewer", "GET", f"/payment-links/{uuid4()}")).status_code == 404

    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        events = list(
            await s.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "payment_link.created")
                .order_by(AuditEvent.seq)
            )
        )
    assert [e.data["code"] for e in events] == [code, other["code"]]


async def test_the_qr_code_holds_the_upi_address_or_the_page(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await with_payee(client, test_db)
    made = await t.made("marketer", "POST", "/payment-links", link())
    svg = await t.call("viewer", "GET", f"/payment-links/{made['id']}/qr")
    assert svg.status_code == 200
    assert svg.headers["content-type"] == "image/svg+xml"
    assert svg.content == qr.image(made["upi_uri"], "svg")
    png = await t.call("viewer", "GET", f"/payment-links/{made['id']}/qr?holds=page&format=png")
    assert png.headers["content-type"] == "image/png"
    assert png.content == qr.image(made["page_url"], "png")
    assert f"{made['code']}-page.png" in png.headers["content-disposition"]


async def test_the_public_page_shows_the_link_and_counts_opens_until_archived(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await with_payee(client, test_db)
    made = await t.made("marketer", "POST", "/payment-links", link(amount_minor=10_000))
    token = made["page_url"].rsplit("/", 1)[1]

    page = await client.get(f"/api/v1/pay/{token}")
    assert page.status_code == 200, page.text
    shown = page.json()
    assert (shown["payee_name"], shown["upi_id"], shown["amount_minor"], shown["active"]) == (
        "Hill Stays",
        "hillstays@okaxis",
        10_000,
        True,
    )
    assert shown["upi_uri"] == made["upi_uri"]
    # Reading the page counts nothing; the browser's own call does.
    assert (await t.made("viewer", "GET", f"/payment-links/{made['id']}", None))["opens"] == 0
    for _ in range(3):
        assert (await client.post(f"/api/v1/pay/{token}/opened")).status_code == 204
    assert (await t.made("viewer", "GET", f"/payment-links/{made['id']}", None))["opens"] == 3
    assert (await listed(t))[0]["opens"] == 3

    # A token that is not ours, or was changed, is a 404 that says nothing more.
    forged = tokens.token(b"another-key", UUID(t.org), UUID(made["id"]))
    assert (await client.get(f"/api/v1/pay/{forged}")).status_code == 404
    assert (await client.post(f"/api/v1/pay/{forged}/opened")).status_code == 404
    gone = tokens.token(get_settings().payment_link_token_key, UUID(t.org), uuid4())
    assert (await client.get(f"/api/v1/pay/{gone}")).status_code == 404

    assert (
        await t.call("viewer", "POST", f"/payment-links/{made['id']}/archive")
    ).status_code == 403
    archived = await t.made("marketer", "POST", f"/payment-links/{made['id']}/archive", None)
    assert archived["status"] == "archived"
    assert archived["archived_at"] is not None
    again = await t.made("marketer", "POST", f"/payment-links/{made['id']}/archive", None)
    assert again["archived_at"] == archived["archived_at"]
    after = (await client.get(f"/api/v1/pay/{token}")).json()
    assert (after["active"], after["upi_id"], after["upi_uri"]) == (False, "", "")
    assert (await client.post(f"/api/v1/pay/{token}/opened")).status_code == 404
    qr_gone = await t.call("viewer", "GET", f"/payment-links/{made['id']}/qr")
    assert (qr_gone.status_code, qr_gone.json()["code"]) == (409, "link_archived")
    assert await listed(t, query="?status=active") == []


async def test_a_changed_upi_id_reaches_every_page_and_marks_older_links(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await with_payee(client, test_db)
    made = await t.made("marketer", "POST", "/payment-links", link())
    token = made["page_url"].rsplit("/", 1)[1]
    await t.made("owner", "PUT", "/payment-payee", {**PAYEE, "upi_id": "new@ybl", "merchant": True})
    shown = (await client.get(f"/api/v1/pay/{token}")).json()
    assert shown["upi_id"] == "new@ybl"
    assert f"tr={made['code']}" in shown["upi_uri"]
    assert (await t.made("viewer", "GET", f"/payment-links/{made['id']}", None))[
        "payee_current"
    ] is False


async def test_another_organization_reaches_no_link(
    client: AsyncClient, test_db: DbHandles
) -> None:
    a = await with_payee(client, test_db)
    b = await with_payee(client, test_db, upi_id="other@ybl")
    theirs = await b.made("marketer", "POST", "/payment-links", link(name="B's link"))
    assert (await a.call("owner", "GET", f"/payment-links/{theirs['id']}")).status_code == 404
    assert (await a.call("owner", "GET", f"/payment-links/{theirs['id']}/qr")).status_code == 404
    assert (
        await a.call("owner", "POST", f"/payment-links/{theirs['id']}/archive")
    ).status_code == 404
    assert await listed(a, "owner") == []
    # A token naming A's organization and B's link finds nothing: the page reads inside
    # the organization the token names.
    crossed = tokens.token(get_settings().payment_link_token_key, UUID(a.org), UUID(theirs["id"]))
    assert (await client.get(f"/api/v1/pay/{crossed}")).status_code == 404
    assert (await client.post(f"/api/v1/pay/{crossed}/opened")).status_code == 404
