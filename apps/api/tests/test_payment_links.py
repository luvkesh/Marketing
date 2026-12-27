"""Tracked UPI payment links and QR codes (backlog EP.1)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl, quote, urlsplit
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select, text

from mos.audit.models import AuditEvent
from mos.commerce import api as commerce
from mos.commerce.models import CustomerOrder, OrderTouchpoint
from mos.core.config import get_settings
from mos.core.db import OrgContext, tenant_session
from mos.paylinks import qr, service, tokens, upi
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, user_id_of
from tests.test_calendar import Team, team
from tests.test_campaigns import YEAR
from tests.test_commerce_ingest import Shop


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


PAYEE = {"upi_id": "Hillstays@OkAxis", "payee_name": "Hill  Stays", "merchant": False}


def link(**fields: Any) -> dict[str, Any]:
    return {"name": "Diwali poster, shop window", "placement": "poster", **fields}


def page_token(t: Team, made: dict[str, Any]) -> str:
    """The token of the link's long page address (the short address stands for it)."""
    return tokens.token(get_settings().payment_link_token_key, UUID(t.org), UUID(made["id"]))


async def listed(t: Team, who: str = "viewer", query: str = "") -> list[dict[str, Any]]:
    r = await t.call(who, "GET", f"/payment-links{query}")
    assert r.status_code == 200, r.text
    out: list[dict[str, Any]] = r.json()
    return out


async def put_payee(
    t: Team, body: dict[str, Any], who: str = "owner", *, mfa: bool = True
) -> Response:
    """Naming the UPI ID needs a second factor used just now (MFA step-up)."""
    return await t.client.put(
        f"{t.base}/payment-payee", json=body, headers=auth(t.subs[who], mfa=mfa)
    )


async def set_payee(t: Team, body: dict[str, Any]) -> dict[str, Any]:
    r = await put_payee(t, body)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def with_payee(client: AsyncClient, test_db: DbHandles, **fields: Any) -> Team:
    t = await team(client, test_db)
    await set_payee(t, {**PAYEE, **fields})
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
        assert (await put_payee(t, PAYEE, who)).status_code == 403
    # An owner who has not just used a second factor is asked to (RFC 9470).
    stale = await put_payee(t, PAYEE, mfa=False)
    assert stale.status_code == 401
    assert "insufficient_user_authentication" in stale.headers["www-authenticate"]
    bad = await put_payee(t, {**PAYEE, "upi_id": "not a upi id"})
    assert (bad.status_code, bad.json()["code"]) == (422, "invalid_upi_id")

    first = await set_payee(t, PAYEE)
    assert (first["upi_id"], first["payee_name"]) == ("hillstays@okaxis", "Hill Stays")
    # The same again changes nothing, and is not audited again.
    await set_payee(t, PAYEE)
    changed = await set_payee(t, {**PAYEE, "upi_id": "hill@ybl"})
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
    await set_payee(t, PAYEE)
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
    # The address to share is short; it stands for the page's long, signed address.
    base, short_code = made["page_url"].rsplit("/", 1)
    assert base == "http://localhost:3000/l"
    assert len(short_code) == 8
    assert set(short_code) <= set(service.ALPHABET)
    behind = await client.post(f"/api/v1/pay/short/{short_code.lower()}")
    assert behind.status_code == 200, behind.text
    assert (behind.json()["kind"], behind.json()["url"]) == ("pay", None)
    assert tokens.read(key, behind.json()["token"]) == (UUID(t.org), UUID(made["id"]))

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
    token = page_token(t, made)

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
    # The page names the business, never the link's name, which only the team sees.
    assert "name" not in shown
    assert shown["brand"]
    code = await client.get(f"/api/v1/pay/{token}/qr")
    assert code.headers["content-type"] == "image/svg+xml"
    assert code.content == qr.image(made["upi_uri"], "svg")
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
    assert (await client.get(f"/api/v1/pay/{token}/qr")).status_code == 404
    qr_gone = await t.call("viewer", "GET", f"/payment-links/{made['id']}/qr")
    assert (qr_gone.status_code, qr_gone.json()["code"]) == (409, "link_archived")
    assert await listed(t, query="?status=active") == []


async def test_a_changed_upi_id_reaches_every_page_and_marks_older_links(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await with_payee(client, test_db)
    made = await t.made("marketer", "POST", "/payment-links", link())
    token = page_token(t, made)
    await set_payee(t, {**PAYEE, "upi_id": "new@ybl", "merchant": True})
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


# --- payments (backlog P.1.2) -----------------------------------------------------------------

NOW = datetime.now(UTC)


def paid(reference: str = "412345678901", **fields: Any) -> dict[str, Any]:
    return {
        "amount_minor": 49_900,
        "paid_at": (NOW - timedelta(hours=2)).isoformat(),
        "reference": reference,
        **fields,
    }


async def analyst_team(client: AsyncClient, test_db: DbHandles) -> Team:
    t = await with_payee(client, test_db)
    owner_id = await user_id_of(client, t.subs["owner"])
    t.subs["analyst"], _ = await add_member(test_db, UUID(t.org), owner_id, "analyst")
    return t


async def test_a_recorded_payment_counts_once_as_an_order_with_its_link_as_the_touchpoint(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await analyst_team(client, test_db)
    campaign = await t.made(
        "marketer", "POST", "/campaigns", {"name": "Diwali", "campaign_type": "seasonal", **YEAR}
    )
    made = await t.made(
        "marketer",
        "POST",
        "/payment-links",
        link(placement="whatsapp", campaign_id=campaign["id"]),
    )
    path = f"/payment-links/{made['id']}/payments"
    # No payment yet: the money is unknown, not zero.
    assert (made["payments"], made["received"]["status"], made["received"]["value"]) == (
        0,
        "unavailable",
        None,
    )
    for who in ("marketer", "viewer", "approver"):
        assert (await t.call(who, "POST", path, paid())).status_code == 403

    first = await t.call("analyst", "POST", path, paid(reference=" 4123 4567 8901 "))
    assert first.status_code == 201, first.text
    payment = first.json()
    assert (payment["reference"], payment["status"], payment["source"]) == (
        "412345678901",
        "counted",
        "manual",
    )
    again = await t.call("owner", "POST", path, paid())
    assert (again.status_code, again.json()["code"]) == (409, "reference_taken")
    for bad, code in (
        (paid("AB1"), None),
        (paid("has-dashes-1234"), "invalid_reference"),
        (paid("412345678902", paid_at="2026-12-01T10:00:00"), "invalid_time"),
        (paid("412345678903", paid_at=(NOW + timedelta(days=1)).isoformat()), "invalid_time"),
    ):
        r = await t.call("analyst", "POST", path, bad)
        assert r.status_code == 422, r.text
        if code:
            assert r.json()["code"] == code
    await t.made("analyst", "POST", path, paid("412345678904", amount_minor=10_000))

    shown = await t.made("viewer", "GET", f"/payment-links/{made['id']}", None)
    assert (shown["payments"], shown["received"]["value"], shown["received"]["currency"]) == (
        2,
        "59900",
        "INR",
    )
    assert shown["received"]["classification"] == "calculated"

    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        order = await s.scalar(
            select(CustomerOrder).where(CustomerOrder.id == UUID(payment["order_id"]))
        )
        assert order is not None
        assert (order.source, order.data_realm, order.value_minor, order.currency) == (
            "paylink",
            "live",
            49_900,
            "INR",
        )
        assert order.external_id == f"paylink:{made['code']}:412345678901"
        touch = await s.scalar(select(OrderTouchpoint).where(OrderTouchpoint.order_id == order.id))
        assert touch is not None
        assert (touch.channel, touch.utm_medium, touch.utm_content) == (
            "whatsapp",
            "payment_link",
            made["code"],
        )
        assert touch.campaign_ref == UUID(campaign["id"])
        orders = await s.scalar(select(func.count()).select_from(CustomerOrder))
        assert orders == 2
        events = list(
            await s.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "payment_link.payment_recorded")
                .order_by(AuditEvent.seq)
            )
        )
    assert [e.data["reference"] for e in events] == ["412345678901", "412345678904"]


async def test_a_fixed_amount_link_takes_only_its_amount(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await analyst_team(client, test_db)
    made = await t.made("marketer", "POST", "/payment-links", link(amount_minor=49_900))
    path = f"/payment-links/{made['id']}/payments"
    wrong = await t.call("analyst", "POST", path, paid(amount_minor=50_000))
    assert (wrong.status_code, wrong.json()["code"]) == (422, "amount_mismatch")
    assert (await t.call("analyst", "POST", path, paid())).status_code == 201
    # An archived link still takes payments: its poster is still on the wall.
    await t.made("marketer", "POST", f"/payment-links/{made['id']}/archive", None)
    assert (await t.call("analyst", "POST", path, paid("412345678999"))).status_code == 201


async def test_an_undone_payment_leaves_the_totals_and_refunds_its_order(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await analyst_team(client, test_db)
    made = await t.made("marketer", "POST", "/payment-links", link())
    path = f"/payment-links/{made['id']}/payments"
    kept = await t.made("analyst", "POST", path, paid("412345678901", amount_minor=20_000))
    wrong = await t.made("analyst", "POST", path, paid("412345678902", amount_minor=70_000))
    undo = f"{path}/{wrong['id']}/undo"
    assert (await t.call("marketer", "POST", undo, {"reason": "typed twice"})).status_code == 403
    assert (await t.call("analyst", "POST", undo, {"reason": " "})).status_code == 422
    undone = await t.made("analyst", "POST", undo, {"reason": "entered on the wrong link"})
    assert (undone["status"], undone["undone_reason"]) == ("undone", "entered on the wrong link")
    again = await t.made("analyst", "POST", undo, {"reason": "second try"})
    assert (again["undone_at"], again["undone_reason"]) == (
        undone["undone_at"],
        "entered on the wrong link",
    )
    assert (
        await t.call("analyst", "POST", f"{path}/{uuid4()}/undo", {"reason": "none"})
    ).status_code == 404

    rows = (await t.call("viewer", "GET", path)).json()
    assert {r["id"]: r["status"] for r in rows} == {kept["id"]: "counted", wrong["id"]: "undone"}
    shown = await t.made("viewer", "GET", f"/payment-links/{made['id']}", None)
    assert (shown["payments"], shown["received"]["value"]) == (1, "20000")
    # Undone on purpose, with a reason: the same payment can be recorded again, corrected
    # (t5-5). Its first order stays undone; the corrected one is a new order.
    fixed = await t.made("analyst", "POST", path, paid("412345678902", amount_minor=60_000))
    assert (fixed["id"], fixed["status"], fixed["undone_reason"]) == (wrong["id"], "counted", None)
    assert fixed["order_id"] != wrong["order_id"]
    twice = await t.call("analyst", "POST", path, paid("412345678902", amount_minor=60_000))
    assert (twice.status_code, twice.json()["code"]) == (409, "reference_taken")
    shown = await t.made("viewer", "GET", f"/payment-links/{made['id']}", None)
    assert (shown["payments"], shown["received"]["value"]) == (2, "80000")

    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        order = await s.scalar(
            select(CustomerOrder).where(CustomerOrder.id == UUID(wrong["order_id"]))
        )
        assert order is not None
        assert (order.value_minor, order.refunded_minor) == (70_000, 70_000)
        window = (UUID(t.brand), NOW - timedelta(days=1), NOW + timedelta(days=1))
        revenue = await commerce.revenue(s, *window)
        listed_orders = await commerce.orders(s, *window)
    # A mistake was never a sale, so it is not a refund either (w1-2): two orders, no
    # refunds, and the undone one is not in the list of orders.
    lines = [(r.currency, r.orders, r.gross_minor, r.refunded_minor, r.net_minor) for r in revenue]
    assert lines == [("INR", 2, 80_000, 0, 80_000)]
    assert {o.id for o in listed_orders} == {UUID(kept["order_id"]), UUID(fixed["order_id"])}
    # And undone again, it leaves the totals again.
    await t.made("analyst", "POST", f"{path}/{fixed['id']}/undo", {"reason": "still wrong"})
    shown = await t.made("viewer", "GET", f"/payment-links/{made['id']}", None)
    assert (shown["payments"], shown["received"]["value"]) == (1, "20000")


async def test_a_payment_before_the_link_was_made_is_refused_and_a_payer_reaches_their_contact(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await analyst_team(client, test_db)
    made = await t.made("marketer", "POST", "/payment-links", link())
    path = f"/payment-links/{made['id']}/payments"
    early = paid("712345678901", paid_at=(NOW - timedelta(days=400)).isoformat())
    r = await t.call("analyst", "POST", path, early)
    assert (r.status_code, r.json()["code"]) == (422, "before_link")
    asha = await t.made(
        "marketer", "POST", "/contacts", {"email": "asha@example.in", "phone": "+91 98450 12345"}
    )
    by_phone = paid("712345678902", customer_phone="98450 12345")
    mistake = await t.made("analyst", "POST", path, by_phone)
    # Undone as a mistake, it is not the payer's order, nor a refund to them (w1-2).
    await t.made("analyst", "POST", f"{path}/{mistake['id']}/undo", {"reason": "गलत 🙏 typo"})
    timeline = await t.made("marketer", "GET", f"/contacts/{asha['id']}/timeline", None)
    assert timeline["orders"] == []
    assert not [i for i in timeline["items"] if i["kind"] == "order"]
    await t.made("analyst", "POST", path, by_phone)
    bad = paid("712345678903", customer_email="not an address")
    r = await t.call("analyst", "POST", path, bad)
    assert (r.status_code, r.json()["code"]) == (422, "invalid_customer")
    timeline = await t.made("marketer", "GET", f"/contacts/{asha['id']}/timeline", None)
    assert [o["orders"] for o in timeline["orders"]] == [1]


async def test_the_summary_adds_up_links_in_a_window_and_is_unavailable_without_payments(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await analyst_team(client, test_db)
    empty = await t.made("viewer", "GET", "/payment-links-summary", None)
    assert (empty["payments"], empty["received"]["status"], empty["links"]) == (
        0,
        "unavailable",
        [],
    )
    poster = await t.made("marketer", "POST", "/payment-links", link())
    bio = await t.made(
        "marketer", "POST", "/payment-links", link(name="Bio", placement="instagram")
    )
    await t.made("marketer", "POST", "/payment-links", link(name="Unused"))
    # The poster went up two months ago (a payment is never earlier than its link).
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE payment_link SET created_at = :at WHERE id = :id"),
            {"at": NOW - timedelta(days=60), "id": poster["id"]},
        )
    old = (NOW - timedelta(days=40)).isoformat()
    for target, body in (
        (poster, paid("412345678901", amount_minor=10_000)),
        (poster, paid("412345678902", amount_minor=15_000, paid_at=old)),
        (bio, paid("412345678903", amount_minor=90_000)),
    ):
        await t.made("analyst", "POST", f"/payment-links/{target['id']}/payments", body)

    whole = await t.made("viewer", "GET", "/payment-links-summary", None)
    assert (whole["payments"], whole["received"]["value"]) == (3, "115000")
    assert [(r["code"], r["payments"], r["received"]["value"]) for r in whole["links"]] == [
        (bio["code"], 1, "90000"),
        (poster["code"], 2, "25000"),
    ]
    start = quote((NOW - timedelta(days=7)).isoformat())
    recent = await t.made("viewer", "GET", f"/payment-links-summary?start={start}", None)
    assert (recent["payments"], recent["received"]["value"]) == (2, "100000")
    # The Money page's window: full days in the brand's time zone.
    today = NOW.astimezone(ZoneInfo("Asia/Kolkata")).date()
    days = f"first_day={today - timedelta(days=6)}&last_day={today}"
    week = await t.made("viewer", "GET", f"/payment-links-summary?{days}", None)
    assert (week["payments"], week["received"]["value"]) == (2, "100000")
    half = await t.call("viewer", "GET", f"/payment-links-summary?first_day={today}")
    assert (half.status_code, half.json()["code"]) == (422, "invalid_window")
    bad = await t.call("viewer", "GET", "/payment-links-summary?start=2026-12-01T00:00:00")
    assert (bad.status_code, bad.json()["code"]) == (422, "invalid_window")


async def test_another_organization_records_nothing_on_a_link(
    client: AsyncClient, test_db: DbHandles
) -> None:
    a = await analyst_team(client, test_db)
    b = await analyst_team(client, test_db)
    theirs = await b.made("marketer", "POST", "/payment-links", link())
    payment = await b.made("analyst", "POST", f"/payment-links/{theirs['id']}/payments", paid())
    path = f"/payment-links/{theirs['id']}/payments"
    assert (await a.call("analyst", "POST", path, paid("412345678955"))).status_code == 404
    assert (await a.call("analyst", "GET", path)).status_code == 404
    undo = await a.call("analyst", "POST", f"{path}/{payment['id']}/undo", {"reason": "not mine"})
    assert undo.status_code == 404
    # The same reference in another organization is another payment.
    mine = await a.made("marketer", "POST", "/payment-links", link())
    assert (
        await a.call("analyst", "POST", f"/payment-links/{mine['id']}/payments", paid())
    ).status_code == 201
    assert (await a.made("viewer", "GET", "/payment-links-summary", None))["payments"] == 1


async def test_a_paid_link_finishes_the_booking_and_earns_points_and_undone_takes_them_back(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await analyst_team(client, test_db)
    shop = Shop(client, t.org, t.brand, t.subs["owner"], t.subs["marketer"])
    started = (NOW - timedelta(hours=3)).isoformat()
    co = {
        "external_id": "CO-PAY",
        "started_at": started,
        "currency": "INR",
        "value_minor": 49_900,
        "customer": {"email": "payer@example.in"},
    }
    r = await shop.send(await shop.issue(), "checkouts", {"checkouts": [co]})
    assert r.status_code == 200, r.text
    terms = {
        "name": "Points",
        "starts_on": (NOW - timedelta(days=30)).date().isoformat(),
        "currency": "INR",
        "unit_minor": 10_000,
        "points_per_unit": 1,
    }
    await t.made("owner", "PUT", "/loyalty-programme", terms)
    await t.made("owner", "POST", "/loyalty-programme/status", {"status": "active"})

    made = await t.made("marketer", "POST", "/payment-links", link())
    path = f"/payment-links/{made['id']}/payments"
    payment = await t.made(
        "analyst", "POST", path, paid("812345678901", customer_email="payer@example.in")
    )
    [checkout] = (await t.call("viewer", "GET", "/checkouts")).json()
    assert checkout["status"] == "recovered"
    balances = (await t.call("viewer", "GET", "/loyalty-programme/balances")).json()
    assert [b["points"] for b in balances] == [4]

    await t.made("analyst", "POST", f"{path}/{payment['id']}/undo", {"reason": "wrong link"})
    assert (await t.call("viewer", "GET", "/loyalty-programme/balances")).json() == []
