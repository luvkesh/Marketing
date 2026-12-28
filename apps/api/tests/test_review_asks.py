"""Review Magnet (backlog RM.1): one review ask per order, the same way for every customer,
only to contacts who agreed, never twice within the gap, and sent through the gateway as
one email campaign; messages that offer something or ask for a good review are refused."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.review_asks import sending, service
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, team
from tests.test_commerce_ingest import Shop, order
from tests.test_email_campaigns import contact, system, twin, until_done
from tests.test_publications import approved_adaptation, connect

IST = ZoneInfo("Asia/Kolkata")
LINK = "https://g.page/r/CdEmoFareS0mEBAI/review"
ASK = {
    "subject": "How was your trip?",
    "preheader": "Tell others what you thought",
    "text": f"Thank you for flying with us. Tell others how it went, good or bad: {LINK}",
}


# --- the words (no database) --------------------------------------------------------------


def test_a_message_must_carry_the_link_and_offer_nothing_for_a_review() -> None:
    assert service.message_problems(ASK["text"], LINK) == []
    rules = [p["rule"] for p in service.message_problems("Please review us!", LINK)]
    assert rules == ["link_missing"]
    bribe = f"Leave a review and get 10% off your next trip, or a free upgrade: {LINK}"
    [found] = service.message_problems(bribe, LINK)
    assert found["rule"] == "incentive"
    assert "“10% off”" in found["detail"]
    assert "“free”" in found["detail"]
    # "Feel free to" offers nothing.
    assert service.message_problems(f"Feel free to tell us anything: {LINK}", LINK) == []
    for gated in (
        f"If you loved your trip, leave us a review: {LINK}",
        f"Give us 5 stars! {LINK}",
        f"We'd love a five-star review {LINK}",
        f"Leave a positive review {LINK}",
    ):
        assert [p["rule"] for p in service.message_problems(gated, LINK)] == ["selective"], gated


def test_the_review_link_is_a_google_address() -> None:
    assert service.review_link(f"  {LINK} ") == LINK
    assert service.review_link("https://search.google.com/local/writereview?placeid=ChIJ") == (
        "https://search.google.com/local/writereview?placeid=ChIJ"
    )
    for bad in (
        "http://g.page/r/abc/review",
        "https://example.com/review",
        "https://g.page.example.com/r/abc",
        "https://user@g.page/r/abc",
    ):
        with pytest.raises(ValueError, match="review link"):
            service.review_link(bad)


def test_quiet_hours_wait_for_their_end() -> None:
    late = datetime(2026, 12, 10, 22, 30, tzinfo=IST)
    assert service.allowed_at(late, IST, time(21, 0), time(9, 0)) == datetime(
        2026, 12, 11, 9, 0, tzinfo=IST
    )
    assert not service.in_quiet(time(12, 0), time(8, 0), time(8, 0))


def test_the_rule_has_no_way_to_choose_who_is_asked() -> None:
    """Google: no asking only happy customers. The rule takes no audience, rating, tag or
    score, so it cannot be told to ask some customers and not others."""
    fields = set(service.ReviewAskRuleIn.model_fields)
    assert fields == {
        "channel",
        "message",
        "review_link",
        "delay_hours",
        "quiet_start",
        "quiet_end",
        "gap_days",
    }


# --- with the database --------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def ask_mail(t: Team, test_db: DbHandles, words: dict[str, str] = ASK) -> dict[str, Any]:
    return await approved_adaptation(
        t, test_db, channel="email", format="newsletter", copy=words, asset_version_ids=[]
    )


def rule_body(mail: dict[str, Any], account: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "channel": "email",
        "message": {
            "adaptation_id": mail["id"],
            "account_id": account["id"],
            "from_local": "hello",
        },
        "review_link": LINK,
        "delay_hours": 24,
        # No quiet hours, whenever the test runs.
        "quiet_start": "00:00:00",
        "quiet_end": "00:00:00",
        **extra,
    }


async def asks(test_db: DbHandles, t: Team) -> dict[str, tuple[str, str | None]]:
    async with test_db.owner_engine.begin() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT o.external_id, a.status, a.reason FROM review_ask a "
                    "JOIN customer_order o ON o.id = a.order_id WHERE a.organization_id = :o"
                ),
                {"o": t.org},
            )
        ).all()
    return {ext: (status, reason) for ext, status, reason in rows}


def now_iso(minutes: float = 0) -> str:
    return (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat()


@pytest.mark.integration
async def test_a_message_that_offers_something_is_refused_and_the_rule_needs_actions_execute(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    account = await connect(t, "simulated_email", f"ask-{uuid4().hex[:8]}")
    no_link = await ask_mail(t, test_db, {**ASK, "text": "Thank you for flying with us."})
    r = await t.call("marketer", "PUT", "/review-ask-rule", rule_body(no_link, account))
    assert (r.status_code, r.json()["code"]) == (422, "ask_not_allowed"), r.text
    assert [d["rule"] for d in r.json()["detail"]] == ["link_missing"]
    # Words that offer something are refused by the same check (unit tests above).
    mail = await ask_mail(t, test_db)
    bad_link = {**rule_body(mail, account), "review_link": "https://example.com/r"}
    assert (await t.call("marketer", "PUT", "/review-ask-rule", bad_link)).status_code == 422

    r = await t.call("viewer", "PUT", "/review-ask-rule", rule_body(mail, account))
    assert r.status_code == 403
    r = await t.call("marketer", "PUT", "/review-ask-rule", rule_body(mail, account))
    assert (r.status_code, r.json()["status"], r.json()["starts_from"]) == (201, "draft", None)
    r = await t.call("viewer", "POST", "/review-ask-rule/status", {"status": "active"})
    assert r.status_code == 403
    r = await t.call("marketer", "POST", "/review-ask-rule/status", {"status": "active"})
    assert (r.status_code, r.json()["status"]) == (200, "active"), r.text
    started = r.json()["starts_from"]
    # A change is a draft again; the start stays, so no order is asked about twice or lost.
    r = await t.call("marketer", "PUT", "/review-ask-rule", rule_body(mail, account))
    assert (r.json()["status"], r.json()["version"], r.json()["starts_from"]) == (
        "draft",
        2,
        started,
    )


@pytest.mark.integration
async def test_every_order_gets_one_ask_the_same_way_and_nobody_is_asked_twice_in_the_gap(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore, t: Team
) -> None:
    ref = f"ask-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    mail = await ask_mail(t, test_db)
    await contact(t, "asha@example.test", realm="live")
    await contact(t, "bina@example.test", opted_in=False, realm="live")
    shop = Shop(client, t.org, t.brand, t.subs["owner"], t.subs["marketer"])
    key = await shop.issue()
    # Before the rule is on: never asked about.
    early = order("ORD-EARLY", ordered_at=now_iso(5), customer={"email": "asha@example.test"})
    assert (await shop.send(key, "orders", {"orders": [early]})).status_code == 200

    await t.made("marketer", "PUT", "/review-ask-rule", rule_body(mail, account))
    await t.made("marketer", "POST", "/review-ask-rule/status", {"status": "active"})
    batch = [
        order("ORD-ASHA", ordered_at=now_iso(), customer={"email": "asha@example.test"}),
        order("ORD-ASHA-2", ordered_at=now_iso(), customer={"email": "asha@example.test"}),
        order("ORD-BINA", ordered_at=now_iso(), customer={"email": "bina@example.test"}),
        order("ORD-STRANGER", ordered_at=now_iso(), customer={"email": "who@example.test"}),
        order("ORD-NOBODY", ordered_at=now_iso()),
    ]
    r = await shop.send(key, "orders", {"orders": batch})
    assert r.status_code == 200, r.text
    again = await shop.send(key, "orders", {"orders": batch})
    assert again.status_code == 200
    assert await asks(test_db, t) == {
        "ORD-ASHA": ("planned", None),
        "ORD-ASHA-2": ("skipped", "asked_recently"),
        "ORD-BINA": ("skipped", "no_consent"),
        "ORD-STRANGER": ("skipped", "no_contact"),
        "ORD-NOBODY": ("skipped", "no_customer"),
    }
    listed = (await t.call("viewer", "GET", "/review-asks")).json()
    assert len(listed) == 5
    assert "example.test" not in str(listed)
    summary = (await t.call("viewer", "GET", "/review-asks/summary")).json()
    assert summary["counts"] == {"planned": 1, "skipped": 4}

    # Not due yet: nothing goes.
    ctx = system(t)
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert (await sending.run(session, ctx)).requested == 0
    # The simulated email provider sends to demo contacts only.
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE contact SET data_realm = 'demo' WHERE organization_id = :o"),
            {"o": t.org},
        )
    later = datetime.now(UTC) + timedelta(hours=25)
    async with tenant_session(ctx, test_db.app_maker) as session:
        done = await sending.run(session, ctx, now=later)
    assert (done.rules, done.requested, done.failed) == (1, 1, 0), done
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert (await sending.run(session, ctx, now=later)).requested == 0

    sent = (await t.call("viewer", "GET", "/email-campaigns")).json()
    assert len(sent) == 1, sent
    assert (sent[0]["recipient_count"], sent[0]["name"][:11]) == (1, "Review asks")
    assert await until_done(t, test_db, s3_store, sent[0]) == "sent"
    assert [m.to for m in twin().sent(ref)] == ["asha@example.test"]
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert (await sending.run(session, ctx, now=later)).sent == 1
    assert (await asks(test_db, t))["ORD-ASHA"] == ("sent", None)


@pytest.mark.integration
async def test_another_business_sees_no_rule_and_no_asks(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    account = await connect(t, "simulated_email", f"ask-{uuid4().hex[:8]}")
    mail = await ask_mail(t, test_db)
    await t.made("marketer", "PUT", "/review-ask-rule", rule_body(mail, account))
    other = await team(client, test_db)
    assert (await other.call("viewer", "GET", "/review-ask-rule")).status_code == 404
    assert (await other.call("viewer", "GET", "/review-asks")).json() == []
    # Their own brand path cannot reach ours either.
    r = await client.get(
        f"/api/v1/orgs/{t.org}/brands/{t.brand}/review-ask-rule",
        headers=auth(other.subs["viewer"]),
    )
    assert r.status_code in (403, 404)
