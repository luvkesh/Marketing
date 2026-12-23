"""Payments a brand's own Razorpay account reports by webhook (backlog P.1.4, part 1)."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select

from mos.audit.models import AuditEvent
from mos.connectors.razorpay import events
from mos.core.db import OrgContext, tenant_session
from mos.paylinks.models import PaymentProviderEvent
from mos.vault.models import VaultSecret
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team
from tests.test_payment_links import analyst_team, link, paid

pytestmark = pytest.mark.integration
PAID_AT = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=5)


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


def credited(
    qr_id: str,
    payment_id: str = "pay_HO2fEpc9JeOQU5",
    *,
    amount: int = 49_900,
    rrn: str | None = "116812981837",
    status: str = "captured",
    currency: str = "INR",
    event: str = "qr_code.credited",
    payer: dict[str, str] | None = None,
) -> bytes:
    payment: dict[str, Any] = {
        "id": payment_id,
        "entity": "payment",
        "amount": amount,
        "currency": currency,
        "status": status,
        "method": "upi",
        "vpa": "payer@okhdfcbank",
        "created_at": int(PAID_AT.timestamp()),
        "acquirer_data": {"rrn": rrn} if rrn else {},
        **(payer or {}),
    }
    body = {
        "entity": "event",
        "account_id": "acc_test",
        "event": event,
        "contains": ["payment", "qr_code"],
        "payload": {
            "payment": {"entity": payment},
            "qr_code": {"entity": {"id": qr_id, "entity": "qr_code", "usage": "multiple_use"}},
        },
        "created_at": int(PAID_AT.timestamp()),
    }
    # Spacing of its own: the signature is over these exact bytes.
    return json.dumps(body, indent=1).encode()


async def make_secret(t: Team, who: str = "owner", *, mfa: bool = True) -> Response:
    return await t.client.post(
        f"{t.base}/payment-provider/secret", headers=auth(t.subs[who], mfa=mfa)
    )


async def connected(client: AsyncClient, test_db: DbHandles) -> tuple[Team, str, str]:
    """A team whose owner made a webhook secret: the team, the hook's path, the secret."""
    t = await analyst_team(client, test_db)
    r = await make_secret(t)
    assert r.status_code == 201, r.text
    return (
        t,
        urlsplit(r.json()["webhook_url"]).path.replace("/pay/", "/api/v1/pay/", 1),
        r.json()["secret"],
    )


async def send(
    client: AsyncClient,
    hook: str,
    secret: str,
    body: bytes,
    event_id: str = "evt_1",
    *,
    signature: str | None = None,
) -> Response:
    return await client.post(
        hook,
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": signature or events.signature(secret.encode(), body),
            "X-Razorpay-Event-Id": event_id,
        },
    )


def test_a_signature_is_over_the_bytes_as_sent() -> None:
    body = b'{"event": "qr_code.credited"}'
    signed = events.signature(b"secret", body)
    assert events.valid(b"secret", body, signed)
    assert events.valid(b"secret", body, f" {signed.upper()} ")
    assert not events.valid(b"secret", b'{"event":"qr_code.credited"}', signed)
    assert not events.valid(b"other", body, signed)


def test_only_a_credited_qr_code_is_read_and_missing_fields_are_said() -> None:
    found = events.parse(credited("qr_HO2e0813YlchUn"))
    assert found is not None
    assert found.credited == events.Credited(
        "qr_HO2e0813YlchUn", "pay_HO2fEpc9JeOQU5", 49_900, "INR", True, PAID_AT, "116812981837"
    )
    other = events.parse(b'{"event": "payment.captured", "payload": {}}')
    assert other is not None
    assert (other.name, other.credited, other.problem) == ("payment.captured", None, None)
    broken = events.parse(b'{"event": "qr_code.credited", "payload": {"payment": {}}}')
    assert broken is not None
    assert broken.credited is None
    assert broken.problem
    assert events.parse(b"not json") is None
    assert events.parse(b"[1]") is None


async def test_only_an_owner_with_a_second_factor_makes_the_secret_and_it_is_shown_once(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await analyst_team(client, test_db)
    before = await t.made("viewer", "GET", "/payment-provider", None)
    assert (before["secret_made_at"], before["last_event"]) == (None, None)
    assert before["events"] == ["qr_code.credited"]
    assert "/pay/hooks/razorpay/" in before["webhook_url"]
    for who in ("marketer", "analyst", "viewer"):
        assert (await make_secret(t, who)).status_code == 403
    assert (await make_secret(t, mfa=False)).status_code == 401

    first = await make_secret(t)
    assert first.status_code == 201, first.text
    assert len(first.json()["secret"]) == 64
    assert first.json()["previous_works_until"] is None
    assert first.json()["webhook_url"] == before["webhook_url"]
    after = await t.made("viewer", "GET", "/payment-provider", None)
    assert after["secret_made_at"] is not None
    assert "secret" not in after
    second = await make_secret(t)
    assert second.json()["secret"] != first.json()["secret"]
    assert second.json()["previous_works_until"] is not None
    async with tenant_session(
        OrgContext(UUID(t.org), "system", None), test_db.app_maker
    ) as session:
        kept = await session.scalar(
            select(func.count())
            .select_from(VaultSecret)
            .where(VaultSecret.purpose == "payment_webhook_key")
        )
        issued = await session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.action == "vault.secret_issued")
        )
    assert (kept, issued) == (2, 2)


async def test_a_reported_payment_counts_once_on_the_link_that_has_the_qr_code(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t, hook, secret = await connected(client, test_db)
    made = await t.made("marketer", "POST", "/payment-links", link(placement="poster"))
    qr_path = f"/payment-links/{made['id']}/razorpay-qr"
    for who in ("marketer", "analyst", "viewer"):
        denied = await t.call(who, "PUT", qr_path, {"qr_id": "qr_HO2e0813YlchUn"})
        assert denied.status_code == 403
    bad = await t.call("owner", "PUT", qr_path, {"qr_id": "HO2e0813YlchUn"})
    assert (bad.status_code, bad.json()["code"]) == (422, "invalid_qr_id")

    # Before the link has the QR code, the event is kept and nothing is counted.
    early = await send(client, hook, secret, credited("qr_HO2e0813YlchUn"), "evt_early")
    assert (early.status_code, early.json()) == (200, {"outcome": "unmatched", "repeated": False})

    named = await t.made("owner", "PUT", qr_path, {"qr_id": " qr_HO2e0813YlchUn "})
    assert named["razorpay_qr_id"] == "qr_HO2e0813YlchUn"
    other = await t.made("marketer", "POST", "/payment-links", link(name="Second"))
    taken = await t.call(
        "owner", "PUT", f"/payment-links/{other['id']}/razorpay-qr", {"qr_id": "qr_HO2e0813YlchUn"}
    )
    assert (taken.status_code, taken.json()["code"]) == (409, "qr_taken")

    body = credited("qr_HO2e0813YlchUn")
    first = await send(client, hook, secret, body, "evt_1")
    assert (first.status_code, first.json()) == (200, {"outcome": "counted", "repeated": False})
    # Razorpay sends an event again: nothing changes.
    again = await send(client, hook, secret, body, "evt_1")
    assert again.json() == {"outcome": "counted", "repeated": True}
    # The same payment under another event id is still one payment.
    same = await send(client, hook, secret, body, "evt_2")
    assert same.json() == {"outcome": "already_counted", "repeated": False}

    shown = await t.made("viewer", "GET", f"/payment-links/{made['id']}", None)
    assert (shown["payments"], shown["received"]["value"], shown["received"]["status"]) == (
        1,
        "49900",
        "ok",
    )
    listed = await t.call("viewer", "GET", f"/payment-links/{made['id']}/payments")
    rows: list[dict[str, Any]] = listed.json()
    assert [(p["source"], p["reference"], p["recorded_by"]) for p in rows] == [
        ("razorpay", "116812981837", None)
    ]
    # A person entering the same bank reference by hand is told it is already counted.
    by_hand = await t.call(
        "analyst", "POST", f"/payment-links/{made['id']}/payments", paid("116812981837")
    )
    assert (by_hand.status_code, by_hand.json()["code"]) == (409, "reference_taken")
    # A second payment on the same QR code, with no bank reference, counts by its own id.
    more = await send(
        client,
        hook,
        secret,
        credited("qr_HO2e0813YlchUn", "pay_Second00000001", amount=10_000, rrn=None),
        "evt_3",
    )
    assert more.json()["outcome"] == "counted"
    summary = await t.made("viewer", "GET", "/payment-links-summary", None)
    assert (summary["payments"], summary["received"]["value"]) == (2, "59900")
    state = await t.made("viewer", "GET", "/payment-provider", None)
    assert state["last_event"]["outcome"] == "counted"
    async with tenant_session(
        OrgContext(UUID(t.org), "system", None), test_db.app_maker
    ) as session:
        outcomes = list(
            await session.scalars(
                select(PaymentProviderEvent.outcome).order_by(PaymentProviderEvent.received_at)
            )
        )
        audited = await session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.action == "payment_link.payment_recorded")
        )
        qr_audit = await session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.action == "payment_link.provider_qr_set")
        )
    assert outcomes == ["unmatched", "counted", "already_counted", "counted"]
    assert (audited, qr_audit) == (2, 1)


async def test_a_payment_a_person_recorded_first_is_not_counted_again(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t, hook, secret = await connected(client, test_db)
    made = await t.made("marketer", "POST", "/payment-links", link())
    await t.made(
        "owner", "PUT", f"/payment-links/{made['id']}/razorpay-qr", {"qr_id": "qr_Abc123456"}
    )
    await t.made("analyst", "POST", f"/payment-links/{made['id']}/payments", paid("116812981837"))
    r = await send(client, hook, secret, credited("qr_Abc123456"))
    assert r.json() == {"outcome": "already_counted", "repeated": False}
    assert (await t.made("viewer", "GET", f"/payment-links/{made['id']}", None))["payments"] == 1


async def test_the_payer_razorpay_names_reaches_their_contact(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t, hook, secret = await connected(client, test_db)
    made = await t.made("marketer", "POST", "/payment-links", link())
    await t.made(
        "owner", "PUT", f"/payment-links/{made['id']}/razorpay-qr", {"qr_id": "qr_Abc123456"}
    )
    asha = await t.made("marketer", "POST", "/contacts", {"phone": "+91 98450 12345"})
    payer = {"email": "asha@example.in", "contact": "+919845012345"}
    r = await send(client, hook, secret, credited("qr_Abc123456", payer=payer))
    assert r.json()["outcome"] == "counted"
    # An address that cannot be read is left out; the payment still counts.
    odd = {"email": "not an address", "contact": "x"}
    body = credited("qr_Abc123456", "pay_Second00000001", rrn=None, payer=odd)
    assert (await send(client, hook, secret, body, "evt_2")).json()["outcome"] == "counted"
    timeline = await t.made("marketer", "GET", f"/contacts/{asha['id']}/timeline", None)
    assert [o["orders"] for o in timeline["orders"]] == [1]


async def test_a_wrong_signature_or_address_counts_nothing(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t, hook, secret = await connected(client, test_db)
    made = await t.made("marketer", "POST", "/payment-links", link())
    await t.made(
        "owner", "PUT", f"/payment-links/{made['id']}/razorpay-qr", {"qr_id": "qr_Abc123456"}
    )
    body = credited("qr_Abc123456")

    assert (await send(client, hook, "0" * 64, body)).status_code == 401
    assert (await send(client, hook, secret, body, signature="nonsense")).status_code == 401
    # Signed for other bytes (the body was changed on the way).
    forged = await send(
        client,
        hook,
        secret,
        credited("qr_Abc123456", amount=99_999_00),
        signature=events.signature(secret.encode(), body),
    )
    assert forged.status_code == 401
    assert (await client.post(hook, content=body)).status_code == 401
    changed = hook[:-3] + ("AAA" if not hook.endswith("AAA") else "BBB")
    assert (await send(client, changed, secret, body)).status_code == 404
    assert (await send(client, hook, secret, b"not json")).status_code == 422
    async with tenant_session(
        OrgContext(UUID(t.org), "system", None), test_db.app_maker
    ) as session:
        stored = await session.scalar(select(func.count()).select_from(PaymentProviderEvent))
    assert stored == 0
    assert (await t.made("viewer", "GET", f"/payment-links/{made['id']}", None))["payments"] == 0


async def test_events_that_are_not_captured_rupee_payments_are_kept_and_not_counted(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t, hook, secret = await connected(client, test_db)
    made = await t.made("marketer", "POST", "/payment-links", link())
    await t.made(
        "owner", "PUT", f"/payment-links/{made['id']}/razorpay-qr", {"qr_id": "qr_Abc123456"}
    )
    cases = [
        (credited("qr_Abc123456", event="qr_code.closed"), "ignored"),
        (credited("qr_Abc123456", status="failed"), "ignored"),
        (credited("qr_Abc123456", currency="USD"), "refused"),
        (credited("qr_Abc123456", amount=50), "refused"),
        (b'{"event": "qr_code.credited", "payload": {}}', "refused"),
    ]
    for n, (body, outcome) in enumerate(cases):
        r = await send(client, hook, secret, body, f"evt_{n}")
        assert (r.status_code, r.json()["outcome"]) == (200, outcome), body
    assert (await t.made("viewer", "GET", f"/payment-links/{made['id']}", None))["payments"] == 0


async def test_a_replaced_secret_works_for_a_day_and_another_brands_secret_never(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t, hook, old = await connected(client, test_db)
    made = await t.made("marketer", "POST", "/payment-links", link())
    await t.made(
        "owner", "PUT", f"/payment-links/{made['id']}/razorpay-qr", {"qr_id": "qr_Abc123456"}
    )
    new = (await make_secret(t)).json()["secret"]
    # Razorpay signs retries of older events with the old secret.
    late = await send(client, hook, old, credited("qr_Abc123456"), "evt_old")
    assert late.json()["outcome"] == "counted"
    fresh = await send(
        client,
        hook,
        new,
        credited("qr_Abc123456", "pay_New0000000001", rrn="216812981837"),
        "evt_n",
    )
    assert fresh.json()["outcome"] == "counted"

    # Another organization: its secret signs nothing here, and its events with the same
    # QR code id and event id stay its own.
    b, their_hook, theirs = await connected(client, test_db)
    assert (await send(client, hook, theirs, credited("qr_Abc123456"), "evt_x")).status_code == 401
    assert (await send(client, their_hook, old, credited("qr_Abc123456"))).status_code == 401
    unmatched = await send(client, their_hook, theirs, credited("qr_Abc123456"), "evt_old")
    assert unmatched.json() == {"outcome": "unmatched", "repeated": False}
    assert (await b.made("viewer", "GET", "/payment-links-summary", None))["payments"] == 0
    link_path = f"/payment-links/{made['id']}/razorpay-qr"
    assert (await b.call("owner", "PUT", link_path, {"qr_id": "qr_Other12345"})).status_code == 404
    assert (await t.made("viewer", "GET", "/payment-links-summary", None))["payments"] == 2
