"""What became of a broadcast's messages (backlog 6.6.2): Meta's status webhooks, read with
the WhatsApp account's sync, move each message's delivery forward once, settle a message
whose answer was lost, price what Meta charges by its confirmed rates and opt out a customer
who stopped the business's marketing messages (131050)."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError

from mos.audit.models import AuditEvent
from mos.connectors.sdk import MessageStatus, PermanentError
from mos.connectors.whatsapp_cloud import parse, rates
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations.models import IntegrationAccount
from mos.whatsapp import statuses
from mos.whatsapp.models import BroadcastMessage, message_key
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_ad_launch import budget
from tests.test_calendar import Team, team
from tests.test_publications import connect
from tests.test_whatsapp_broadcasts import (
    ask,
    contact,
    draft,
    opt_in,
    ready,
    recipients,
    shown,
    system,
    until_done,
)

pytestmark = pytest.mark.integration

MARKETING = rates.CARD[("INR", "91")]["MARKETING"]


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.fixture(autouse=True)
def confirmed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Today's rates count as confirmed whenever the suite runs."""
    monkeypatch.setattr(rates, "CONFIRMED_UNTIL", date(2099, 12, 31))


async def read(t: Team, account: dict[str, Any]) -> dict[str, Any]:
    today = datetime.now(UTC).date()
    body = {
        "resource": "messages",
        "window_start": (today - timedelta(days=1)).isoformat(),
        "window_end": (today + timedelta(days=1)).isoformat(),
    }
    r = await t.call("owner", "POST", f"/integrations/{account['id']}/sync", body)
    assert r.status_code in (200, 201), r.text
    return dict(r.json())


async def sent_to(
    t: Team, test_db: DbHandles, store: S3ObjectStore, numbers: list[str], ref: str | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A broadcast sent to contacts with these numbers, and its account."""
    account, template = await ready(t, test_db, store, ref)
    await budget(t, test_db)
    for number in numbers:
        await contact(t, number, opt_in())
    row = (await draft(t, template)).json()
    assert (await ask(t, row)).status_code == 202
    assert await until_done(t, test_db, store, row) == "sent"
    return account, row


async def test_statuses_show_what_became_of_each_message_and_what_it_cost(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    # Delivered; delivered then read; read at once; not delivered (131049); only sent.
    numbers = ["+919876500011", "+919876500018", "+919876500019", "+919876511111"]
    account, row = await sent_to(t, test_db, s3_store, [*numbers, "+919876503333"])
    before = await shown(t, row)
    assert before["delivery"]["waiting"] == 5
    assert before["delivery"]["cost_minor"] == 0

    await read(t, account)
    done = await shown(t, row)
    assert done["delivery"] == {
        "delivered": 3,
        "read": 2,
        "failed": 1,
        "waiting": 1,
        "charged": 3,
        "free": 0,
        "unpriced": 0,
        # Three marketing messages to India, rounded up once.
        "cost_minor": -(-3 * MARKETING // 1_000),
        "opted_out": 0,
        "stopped": 0,
    }
    listed = await recipients(t, row)
    shape = {
        p: (m["status"], m["delivery"], m["pricing_type"], m["charge_per_thousand"])
        for p, m in listed.items()
    }
    assert shape == {
        "+919876500011": ("sent", "delivered", "regular", MARKETING),
        "+919876500018": ("sent", "read", "regular", MARKETING),
        "+919876500019": ("sent", "read", "regular", MARKETING),
        "+919876511111": ("sent", "failed", None, None),
        "+919876503333": ("sent", None, None, None),
    }
    once = listed["+919876500019"]
    assert once["delivered_at"] == once["read_at"]
    assert listed["+919876500018"]["read_at"] > listed["+919876500018"]["delivered_at"]
    assert listed["+919876511111"]["delivery_error"].startswith("(131049)")
    assert listed["+919876500011"]["pricing_category"] == "marketing"

    # The same statuses read again change nothing.
    await read(t, account)
    assert (await shown(t, row))["delivery"] == done["delivery"]
    async with tenant_session(system(t), test_db.app_maker) as session:
        audits = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == statuses.RECORDED)
                .order_by(AuditEvent.seq)
            )
        )
    # Five statuses moved a delivery on; four only said sent. Read again: all nine are known.
    assert [(a.data["changed"], a.data["unchanged"]) for a in audits] == [(5, 4), (0, 9)]
    assert all("98765" not in str(a.data) for a in audits)


async def test_a_lost_answer_is_settled_and_a_customer_who_stopped_marketing_is_opted_out(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"waba-{uuid4().hex[:8]}:lost"
    account, row = await sent_to(t, test_db, s3_store, ["+919876502222", "+919876500021"], ref)
    listed = await recipients(t, row)
    assert {m["status"] for m in listed.values()} == {"unknown"}

    await read(t, account)
    listed = await recipients(t, row)
    assert {p: (m["status"], m["delivery"]) for p, m in listed.items()} == {
        "+919876502222": ("sent", "failed"),
        "+919876500021": ("sent", "delivered"),
    }
    assert all(m["provider_ref"] for m in listed.values())
    assert listed["+919876502222"]["delivery_error"].startswith("(131050)")
    # Counted once: in "not delivered" and as one who stopped, which the page shows inside it.
    delivery = (await shown(t, row))["delivery"]
    assert (delivery["failed"], delivery["opted_out"], delivery["stopped"]) == (1, 1, 1)
    stopped = listed["+919876502222"]["contact_id"]
    r = await t.call("marketer", "GET", f"/contacts/{stopped}")
    assert r.status_code == 200, r.text
    whatsapp = r.json()["channels"]["whatsapp"]
    assert whatsapp["reachable"] is False
    consent = r.json()["history"]
    assert consent[0]["method"] == "marketing_stopped"
    assert consent[0]["status"] == "opted_out"
    other = listed["+919876500021"]["contact_id"]
    r = await t.call("marketer", "GET", f"/contacts/{other}")
    assert r.json()["channels"]["whatsapp"]["reachable"] is True


async def test_free_messages_cost_nothing_and_other_accounts_statuses_change_nothing(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    account, row = await sent_to(t, test_db, s3_store, ["+919876500031", "+919876500032"])
    elsewhere = await connect(t, "simulated_whatsapp", f"waba-{uuid4().hex[:8]}")
    listed = await recipients(t, row)
    first, second = (listed[p] for p in ("+919876500031", "+919876500032"))
    at = datetime.now(UTC)

    def status(m: dict[str, Any], word: str, **extra: Any) -> MessageStatus:
        key = message_key(UUID(row["id"]), UUID(m["contact_id"]))
        return MessageStatus(m["provider_ref"], word, at, key, **extra)  # type: ignore[arg-type]

    free = status(
        first, "delivered", pricing_type="free_customer_service", pricing_category="utility"
    )
    async with tenant_session(system(t), test_db.app_maker) as session:
        mine = await session.get(IntegrationAccount, UUID(account["id"]))
        theirs = await session.get(IntegrationAccount, UUID(elsewhere["id"]))
        assert mine is not None
        assert theirs is not None
        other = await statuses.ingest(session, system(t), theirs, [status(second, "delivered")])
        unnamed = MessageStatus("wamid.X", "delivered", at)
        found = await statuses.ingest(session, system(t), mine, [free, unnamed])
    assert (other.changed, other.unmatched) == (0, 1)
    assert (found.changed, found.unmatched) == (1, 1)
    shown_row = (await shown(t, row))["delivery"]
    assert (shown_row["delivered"], shown_row["free"], shown_row["charged"]) == (1, 1, 0)
    assert shown_row["cost_minor"] == 0

    # Pricing is kept as first given, and nothing moves back.
    later = status(first, "read", pricing_type="regular", pricing_category="marketing")
    async with tenant_session(system(t), test_db.app_maker) as session:
        mine = await session.get(IntegrationAccount, UUID(account["id"]))
        assert mine is not None
        await statuses.ingest(session, system(t), mine, [later, status(first, "failed")])
    again = (await recipients(t, row))["+919876500031"]
    assert (again["delivery"], again["pricing_type"], again["charge_per_thousand"]) == (
        "read",
        "free_customer_service",
        0,
    )
    async with tenant_session(system(t), test_db.app_maker) as session:
        for change in (
            {"delivery": "delivered"},
            {"pricing_type": "regular"},
            {"charge_per_thousand": 5},
        ):
            with pytest.raises(DBAPIError):
                async with session.begin_nested():
                    await session.execute(
                        update(BroadcastMessage)
                        .where(BroadcastMessage.id == UUID(again["id"]))
                        .values(**change)
                    )


async def test_a_charge_past_the_confirmed_rates_is_unpriced_not_free(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    account, row = await sent_to(t, test_db, s3_store, ["+919876500041"])
    monkeypatch.setattr(rates, "CONFIRMED_UNTIL", datetime.now(UTC).date() - timedelta(days=1))
    await read(t, account)
    delivery = (await shown(t, row))["delivery"]
    assert (delivery["charged"], delivery["unpriced"], delivery["cost_minor"]) == (1, 1, None)
    assert (await recipients(t, row))["+919876500041"]["charge_per_thousand"] is None


def test_status_webhooks_are_read_as_meta_sends_them() -> None:
    raw = (
        b'{"object":"whatsapp_business_account","entry":[{"id":"1","changes":[{"field":'
        b'"messages","value":{"messaging_product":"whatsapp","statuses":['
        b'{"id":"wamid.A","status":"delivered","timestamp":"1765000000","recipient_id":'
        b'"919800000101","biz_opaque_callback_data":"whatsapp-broadcast:x:y","pricing":'
        b'{"billable":true,"pricing_model":"PMP","type":"regular","category":"MARKETING"}},'
        b'{"id":"wamid.B","status":"played","timestamp":"1765000001","recipient_id":"1"},'
        b'{"id":"wamid.C","status":"failed","timestamp":"1765000002","recipient_id":"1",'
        b'"errors":[{"code":131026,"title":"Message undeliverable","message":"Message '
        b'undeliverable","error_data":{"details":"Not on WhatsApp"}}]},'
        b'{"id":"wamid.D","status":"warning","timestamp":"1765000003"}]}}]}]}'
    )
    found = parse.statuses(raw)
    assert [(s.platform_message_id, s.status) for s in found] == [
        ("wamid.A", "delivered"),
        ("wamid.B", "read"),
        ("wamid.C", "failed"),
    ]
    a, _, c = found
    assert (a.key, a.pricing_type, a.pricing_category) == (
        "whatsapp-broadcast:x:y",
        "regular",
        "marketing",
    )
    assert a.at == datetime.fromtimestamp(1765000000, UTC)
    assert (c.error_code, c.error) == (131026, "Message undeliverable: Not on WhatsApp")
    assert "919800000101" not in repr(found)
    assert parse.inbound(raw) == ()
    no_id = (
        b'{"entry":[{"changes":[{"field":"messages","value":{"statuses":[{"status":"sent"}]}}]}]}'
    )
    with pytest.raises(PermanentError, match="not readable"):
        parse.statuses(no_id)


def test_only_a_confirmed_rate_prices_a_charge() -> None:
    last = rates.CONFIRMED_UNTIL
    assert rates.charged("INR", "919800000101", "MARKETING", last) == MARKETING
    assert rates.charged("INR", "919800000101", "MARKETING", last + timedelta(days=1)) is None
    assert rates.charged("INR", "14155550123", "MARKETING", last) is None
    assert rates.charged("INR", "919800000101", "SERVICE", last) is None
