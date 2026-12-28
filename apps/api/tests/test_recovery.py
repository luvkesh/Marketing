"""Abandoned booking recovery (backlog H.3.1 to H.3.3): checkouts in, the rule, follow-ups
planned once each, only to contacts who agreed, and cancelled when the booking is made."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.iam import service as iam
from mos.recovery import sending, service
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_commerce_ingest import Shop, order
from tests.test_email_campaigns import contact, email_adaptation, system, twin, until_done
from tests.test_publications import connect

pytestmark = pytest.mark.integration

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime.now(UTC)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def test_quiet_hours_wait_for_their_end_across_midnight() -> None:
    start, end = time(21, 0), time(9, 0)
    late = datetime(2026, 12, 10, 22, 30, tzinfo=IST)
    early = datetime(2026, 12, 11, 7, 0, tzinfo=IST)
    noon = datetime(2026, 12, 11, 12, 0, tzinfo=IST)
    nine = datetime(2026, 12, 11, 9, 0, tzinfo=IST)
    assert service.allowed_at(late, IST, start, end) == nine
    assert service.allowed_at(early, IST, start, end) == nine
    assert service.allowed_at(noon, IST, start, end) == noon
    day = (time(1, 0), time(6, 0))
    assert service.allowed_at(datetime(2026, 12, 11, 2, 0, tzinfo=IST), IST, *day) == datetime(
        2026, 12, 11, 6, 0, tzinfo=IST
    )
    assert not service.in_quiet(time(12, 0), time(8, 0), time(8, 0))
    steps = [{"delay_minutes": 60}, {"delay_minutes": 1440}]
    assert service.due_times(noon, steps) == [
        noon + timedelta(minutes=60),
        noon + timedelta(minutes=1500),
    ]


def quiet_away() -> dict[str, str]:
    """Quiet hours that do not cover the last few hours, whenever the test runs."""
    local = NOW.astimezone(IST)
    return {
        "quiet_start": (local + timedelta(hours=1)).time().replace(microsecond=0).isoformat(),
        "quiet_end": (local + timedelta(hours=2)).time().replace(microsecond=0).isoformat(),
    }


def email_step(mail: dict[str, Any], account: dict[str, Any], delay: int) -> dict[str, Any]:
    return {
        "delay_minutes": delay,
        "channel": "email",
        "adaptation_id": mail["id"],
        "account_id": account["id"],
        "from_local": "bookings",
    }


def ago(hours: float) -> str:
    return (NOW - timedelta(hours=hours)).isoformat()


def checkout(ext: str, email: str | None, started: str) -> dict[str, Any]:
    return {
        "external_id": ext,
        "started_at": started,
        "currency": "INR",
        "value_minor": 849_900,
        "summary": "Delhi to Goa, 2 adults",
        "resume_url": "https://fares.example/resume/1",
        **({"customer": {"email": email}} if email else {}),
    }


async def test_follow_ups_are_planned_once_to_consenting_contacts_and_stop_on_a_booking(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    mail = await email_adaptation(t, test_db)
    await contact(t, "asha@example.test", realm="live")
    await contact(t, "bina@example.test", opted_in=False, realm="live")
    await contact(t, "dev@example.test", realm="live")

    wa = {"delay_minutes": 60, "channel": "whatsapp", "template_id": str(uuid4())}
    r = await t.call("marketer", "PUT", "/recovery-rule", {"steps": [wa]})
    assert (r.status_code, r.json()["code"]) == (422, "unknown_template")
    account = await connect(t, "simulated_email", f"rec-{uuid4().hex[:8]}")
    steps = [email_step(mail, account, 60), email_step(mail, account, 1440)]
    rule = {"steps": steps, **quiet_away(), "follow_up_hours": 72}
    r = await t.call("marketer", "PUT", "/recovery-rule", rule)
    assert (r.status_code, r.json()["status"]) == (201, "draft"), r.text
    r = await t.call("viewer", "POST", "/recovery-rule/status", {"status": "active"})
    assert r.status_code == 403
    r = await t.call("marketer", "POST", "/recovery-rule/status", {"status": "active"})
    assert (r.status_code, r.json()["status"]) == (200, "active"), r.text
    assert r.json()["activated_by"] is not None

    shop = Shop(client, t.org, t.brand, t.subs["owner"], t.subs["marketer"])
    key = await shop.issue()
    batch = [
        checkout("CO-ASHA", "asha@example.test", ago(3)),
        checkout("CO-BINA", "bina@example.test", ago(3)),
        checkout("CO-STRANGER", "nobody@example.test", ago(3)),
        checkout("CO-DEV", "dev@example.test", ago(3)),
        checkout("CO-OLD", "asha@example.test", ago(100)),
    ]
    r = await shop.send(key, "checkouts", {"checkouts": batch})
    assert (r.status_code, r.json()["created"]) == (200, 5), r.text
    again = await shop.send(key, "checkouts", {"checkouts": batch})
    assert again.json()["duplicate"] == 5
    # Dev booked after starting: recovered before anything goes.
    dev = order("ORD-DEV", ordered_at=ago(1), customer={"email": "dev@example.test"})
    assert (await shop.send(key, "orders", {"orders": [dev]})).status_code == 200

    r = await t.call("marketer", "POST", "/recovery-rule/run")
    assert r.json() == {"planned": 1, "skipped": 2, "expired": 1}, r.text
    r = await t.call("marketer", "POST", "/recovery-rule/run")
    assert r.json() == {"planned": 0, "skipped": 0, "expired": 0}

    listed = {c["external_id"]: c for c in (await t.call("viewer", "GET", "/checkouts")).json()}
    assert listed["CO-DEV"]["status"] == "recovered"
    assert listed["CO-OLD"]["status"] == "expired"
    assert (listed["CO-STRANGER"]["has_customer"], listed["CO-STRANGER"]["has_contact"]) == (
        True,
        False,
    )
    assert "example.test" not in str(listed)
    assert "resume_url" not in str(listed)

    async def messages(ext: str) -> list[tuple[int, str, str | None]]:
        r = await t.call("viewer", "GET", f"/checkouts/{listed[ext]['id']}")
        return [(m["step"], m["status"], m["reason"]) for m in r.json()["messages"]]

    assert await messages("CO-ASHA") == [(0, "planned", None)]  # step 2 is a day later
    assert await messages("CO-BINA") == [(0, "skipped", "no_consent")]
    assert await messages("CO-STRANGER") == [(0, "skipped", "no_contact")]
    assert await messages("CO-DEV") == []

    booked = order("ORD-ASHA", ordered_at=ago(0.5), customer={"email": "asha@example.test"})
    assert (await shop.send(key, "orders", {"orders": [booked]})).status_code == 200
    assert await messages("CO-ASHA") == [(0, "cancelled", "recovered")]

    # A changed rule is a draft again until turned on.
    r = await t.call("marketer", "PUT", "/recovery-rule", rule)
    assert (r.status_code, r.json()["status"], r.json()["version"]) == (200, "draft", 2)


async def demo_checkouts(client: AsyncClient, test_db: DbHandles, t: Team, *emails: str) -> None:
    """Checkouts from the signed API (live), moved to the demo realm: the simulated email
    provider sends to demo contacts only."""
    shop = Shop(client, t.org, t.brand, t.subs["owner"], t.subs["marketer"])
    batch = [checkout(f"CO-{e.split('@')[0].upper()}", e, ago(3)) for e in emails]
    r = await shop.send(await shop.issue(), "checkouts", {"checkouts": batch})
    assert r.status_code == 200, r.text
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE checkout SET data_realm = 'demo' WHERE organization_id = :org"),
            {"org": t.org},
        )


async def round_(t: Team, test_db: DbHandles) -> sending.Round:
    ctx = system(t)
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await sending.run(session, ctx)


async def test_due_follow_ups_go_once_as_one_email_campaign_to_those_contacts_only(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore, t: Team
) -> None:
    ref = f"rec-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    mail = await email_adaptation(t, test_db)
    await contact(t, "asha@example.test")
    await contact(t, "ravi@example.test")  # agreed to email, started no booking
    await contact(t, "bina@example.test", opted_in=False)
    rule = {"steps": [email_step(mail, account, 60)], **quiet_away()}
    await t.made("marketer", "PUT", "/recovery-rule", rule)
    await t.made("marketer", "POST", "/recovery-rule/status", {"status": "active"})
    await demo_checkouts(client, test_db, t, "asha@example.test", "bina@example.test")

    done = await round_(t, test_db)
    assert (done.rules, done.planned, done.requested, done.failed) == (1, 1, 1, 0)
    again = await round_(t, test_db)
    assert (again.planned, again.requested) == (0, 0)

    sent = (await t.call("viewer", "GET", "/email-campaigns")).json()
    assert len(sent) == 1, sent
    assert (sent[0]["status"], sent[0]["recipient_count"]) == ("queued", 1)
    assert sent[0]["name"].startswith("Booking follow-up 1")
    assert await until_done(t, test_db, s3_store, sent[0]) == "sent"
    assert [m.to for m in twin().sent(ref)] == ["asha@example.test"]

    settled = await round_(t, test_db)
    assert (settled.sent, settled.requested) == (1, 0)
    listed = {c["external_id"]: c for c in (await t.call("viewer", "GET", "/checkouts")).json()}
    r = await t.call("viewer", "GET", f"/checkouts/{listed['CO-ASHA']['id']}")
    [message] = r.json()["messages"]
    assert (message["status"], message["sent_at"] is not None) == ("sent", True)
    r = await t.call("viewer", "GET", f"/checkouts/{listed['CO-BINA']['id']}")
    assert [(m["status"], m["reason"]) for m in r.json()["messages"]] == [("skipped", "no_consent")]
    assert len(twin().sent(ref)) == 1


async def test_a_sender_who_lost_the_permission_pauses_the_rule_and_nothing_goes(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    account = await connect(t, "simulated_email", f"rec-{uuid4().hex[:8]}")
    mail = await email_adaptation(t, test_db)
    await contact(t, "asha@example.test")
    rule = {"steps": [email_step(mail, account, 60)], **quiet_away()}
    await t.made("marketer", "PUT", "/recovery-rule", rule)
    on = await t.made("marketer", "POST", "/recovery-rule/status", {"status": "active"})
    await demo_checkouts(client, test_db, t, "asha@example.test")
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE membership SET role = 'viewer' WHERE user_id = :u"),
            {"u": on["activated_by"]},
        )

    done = await round_(t, test_db)
    assert (done.requested, len(done.paused)) == (0, 1)
    shown = (await t.call("viewer", "GET", "/recovery-rule")).json()
    assert shown["status"] == "paused"
    assert "actions.execute" in shown["paused_reason"]
    assert (await t.call("viewer", "GET", "/email-campaigns")).json() == []
    assert (await round_(t, test_db)).rules == 0


async def test_no_consent_at_send_time_skips_the_follow_up_and_asks_nothing(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    account = await connect(t, "simulated_email", f"rec-{uuid4().hex[:8]}")
    mail = await email_adaptation(t, test_db)
    asha = await contact(t, "asha@example.test")
    rule = {"steps": [email_step(mail, account, 60)], **quiet_away()}
    await t.made("marketer", "PUT", "/recovery-rule", rule)
    await t.made("marketer", "POST", "/recovery-rule/status", {"status": "active"})
    await demo_checkouts(client, test_db, t, "asha@example.test")
    ctx = system(t)
    async with tenant_session(ctx, test_db.app_maker) as session:
        rule_row = await service.required(session, UUID(t.brand))
        assert rule_row.activated_by is not None
        sender = await iam.context_for(session, UUID(t.org), rule_row.activated_by)
        assert (await service.plan(session, sender, UUID(t.brand))).planned == 1
    # She withdraws consent after the follow-up was planned.
    r = await t.call(
        "marketer",
        "POST",
        f"/contacts/{asha['id']}/consent",
        {"channel": "email", "status": "opted_out", "method": "manual"},
    )
    assert r.status_code in (200, 201), r.text

    done = await round_(t, test_db)
    assert (done.requested, done.skipped) == (0, 1)
    assert (await t.call("viewer", "GET", "/email-campaigns")).json() == []


async def timed_rule(
    client: AsyncClient,
    test_db: DbHandles,
    t: Team,
    steps: list[dict[str, Any]],
    start: datetime,
    quiet: tuple[datetime, datetime],
    hours: int,
) -> None:
    """A rule with quiet hours at these moments (Kolkata wall times) and one demo checkout
    started at ``start``."""
    q0, q1 = (q.astimezone(IST).time().replace(second=0, microsecond=0) for q in quiet)
    rule = {
        "steps": steps,
        "quiet_start": q0.isoformat(),
        "quiet_end": q1.isoformat(),
        "follow_up_hours": hours,
    }
    await t.made("marketer", "PUT", "/recovery-rule", rule)
    await t.made("marketer", "POST", "/recovery-rule/status", {"status": "active"})
    shop = Shop(client, t.org, t.brand, t.subs["owner"], t.subs["marketer"])
    batch = [checkout("CO-ASHA", "asha@example.test", start.isoformat())]
    r = await shop.send(await shop.issue(), "checkouts", {"checkouts": batch})
    assert r.status_code == 200, r.text
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE checkout SET data_realm = 'demo' WHERE organization_id = :org"),
            {"org": t.org},
        )


async def round_at(t: Team, test_db: DbHandles, now: datetime) -> sending.Round:
    ctx = system(t)
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await sending.run(session, ctx, now=now)


async def follow_ups(test_db: DbHandles, t: Team) -> list[tuple[int, str, str | None, str]]:
    async with test_db.owner_engine.begin() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT m.step, m.status, m.reason, c.status FROM recovery_message m "
                    "JOIN checkout c ON c.id = m.checkout_id WHERE m.organization_id = :o "
                    "ORDER BY m.step"
                ),
                {"o": t.org},
            )
        ).all()
    return [(r[0], r[1], r[2], r[3]) for r in rows]


async def test_a_step_held_by_quiet_hours_pushes_the_next_step_back(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    account = await connect(t, "simulated_email", f"rec-{uuid4().hex[:8]}")
    mail = await email_adaptation(t, test_db)
    await contact(t, "asha@example.test")
    start = NOW.replace(second=0, microsecond=0) - timedelta(hours=3)
    steps = [email_step(mail, account, 60), email_step(mail, account, 180)]
    # Quiet from 30 min after the start until 5 h after: step 1 waits until 5 h.
    quiet = (start + timedelta(minutes=30), start + timedelta(hours=5))
    await timed_rule(client, test_db, t, steps, start, quiet, 72)

    after_quiet = start + timedelta(hours=5, minutes=1)
    first = await round_at(t, test_db, after_quiet)
    assert (first.planned, first.requested) == (1, 1)  # step 2 does not go with it
    assert await follow_ups(test_db, t) == [(0, "sending", None, "open")]
    [sent] = (await t.call("viewer", "GET", "/email-campaigns")).json()
    when = after_quiet.astimezone(IST)
    assert sent["name"] == f"Booking follow-up 1, {when:%d %b %H:%M} (Asia/Kolkata)"

    # It went at the end of the quiet hours; step 2 is 3 h after that, not 3 h after its
    # planned time (which had passed already).
    went = start + timedelta(hours=5)
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE recovery_message SET status = 'sent', sent_at = :at "
                "WHERE organization_id = :o AND step = 0"
            ),
            {"o": t.org, "at": went},
        )
    early = await round_at(t, test_db, went + timedelta(hours=2, minutes=59))
    assert (early.planned, early.requested) == (0, 0)
    later = await round_at(t, test_db, went + timedelta(hours=3, minutes=1))
    assert (later.planned, later.requested) == (1, 1)
    assert [s for s, *_ in await follow_ups(test_db, t)] == [0, 1]


async def test_a_follow_up_waiting_past_the_window_is_cancelled_not_sent(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    account = await connect(t, "simulated_email", f"rec-{uuid4().hex[:8]}")
    mail = await email_adaptation(t, test_db)
    await contact(t, "asha@example.test")
    start = NOW.replace(second=0, microsecond=0) - timedelta(hours=6)
    quiet = (start + timedelta(minutes=45), start + timedelta(hours=4))
    await timed_rule(client, test_db, t, [email_step(mail, account, 30)], start, quiet, 1)

    held = await round_at(t, test_db, start + timedelta(minutes=50))
    assert (held.planned, held.requested) == (1, 0)  # due, but quiet hours began
    assert await follow_ups(test_db, t) == [(0, "planned", None, "open")]
    morning = await round_at(t, test_db, start + timedelta(hours=4, minutes=1))
    assert morning.requested == 0
    assert await follow_ups(test_db, t) == [(0, "cancelled", "expired", "expired")]
    assert (await t.call("viewer", "GET", "/email-campaigns")).json() == []


async def _round_at(t: Team, test_db: DbHandles, when: datetime) -> sending.Round:
    ctx = system(t)
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await sending.run(session, ctx, now=when)


async def _messages(t: Team) -> list[tuple[int, str, str | None]]:
    [co] = (await t.call("viewer", "GET", "/checkouts")).json()
    r = await t.call("viewer", "GET", f"/checkouts/{co['id']}")
    return [(m["step"], m["status"], m["reason"]) for m in r.json()["messages"]]


async def test_after_quiet_hours_one_step_goes_and_the_next_counts_from_its_send(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    account = await connect(t, "simulated_email", f"rec-{uuid4().hex[:8]}")
    mail = await email_adaptation(t, test_db)
    await contact(t, "asha@example.test")
    steps = [email_step(mail, account, d) for d in (30, 60, 120)]
    rule = {"steps": steps, "quiet_start": "21:00:00", "quiet_end": "09:00:00"}
    await t.made("marketer", "PUT", "/recovery-rule", rule)
    await t.made("marketer", "POST", "/recovery-rule/status", {"status": "active"})
    local = NOW.astimezone(IST)
    start = (local - timedelta(days=2)).replace(hour=21, minute=15, second=0, microsecond=0)
    nine = (start + timedelta(days=1)).replace(hour=9, minute=5)
    shop = Shop(client, t.org, t.brand, t.subs["owner"], t.subs["marketer"])
    batch = [checkout("CO-ASHA", "asha@example.test", start.isoformat())]
    assert (await shop.send(await shop.issue(), "checkouts", {"checkouts": batch})).status_code
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE checkout SET data_realm = 'demo' WHERE organization_id = :org"),
            {"org": t.org},
        )

    done = await _round_at(t, test_db, nine.astimezone(UTC))
    assert (done.planned, done.requested) == (1, 1)
    [campaign] = (await t.call("viewer", "GET", "/email-campaigns")).json()
    assert campaign["name"] == f"Booking follow-up 1, {nine:%d %b} 09:05 (Asia/Kolkata)"
    # Still sending: step 2 waits.
    assert (await _round_at(t, test_db, (nine + timedelta(hours=2)).astimezone(UTC))).planned == 0
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE recovery_message SET status = 'sent', sent_at = :at"
                " WHERE organization_id = :org AND step = 0"
            ),
            {"at": nine + timedelta(minutes=1), "org": t.org},
        )
    later = await _round_at(t, test_db, (nine + timedelta(minutes=50)).astimezone(UTC))
    assert later.planned == 0  # 60 minutes from the send, not from the booking
    later = await _round_at(t, test_db, (nine + timedelta(minutes=62)).astimezone(UTC))
    assert (later.planned, later.requested) == (1, 1)
    assert [(s, st) for s, st, _ in await _messages(t)] == [(0, "sent"), (1, "sending")]


async def test_a_checkout_that_expired_while_paused_gets_nothing(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    account = await connect(t, "simulated_email", f"rec-{uuid4().hex[:8]}")
    mail = await email_adaptation(t, test_db)
    await contact(t, "asha@example.test")
    local = NOW.astimezone(IST)
    quiet = {
        "quiet_start": (local + timedelta(hours=6)).time().replace(microsecond=0).isoformat(),
        "quiet_end": (local + timedelta(hours=7)).time().replace(microsecond=0).isoformat(),
    }
    rule = {"steps": [email_step(mail, account, 60)], **quiet, "follow_up_hours": 2}
    await t.made("marketer", "PUT", "/recovery-rule", rule)
    await t.made("marketer", "POST", "/recovery-rule/status", {"status": "active"})
    await demo_checkouts(client, test_db, t, "asha@example.test")  # started 3 h ago
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE checkout SET started_at = :at WHERE organization_id = :org"),
            # From the clock now, not NOW: on a slow run NOW is long past and the
            # checkout would already be over its 2 h before the first round.
            {"at": datetime.now(UTC) - timedelta(minutes=90), "org": t.org},
        )
    r = await t.call("marketer", "POST", "/recovery-rule/run")
    assert r.json()["planned"] == 1, r.text
    await t.made("marketer", "POST", "/recovery-rule/status", {"status": "paused"})
    await t.made("marketer", "POST", "/recovery-rule/status", {"status": "active"})

    done = await _round_at(t, test_db, NOW + timedelta(hours=3))
    assert done.requested == 0
    assert await _messages(t) == [(0, "cancelled", "expired")]
    assert (await t.call("viewer", "GET", "/email-campaigns")).json() == []


async def test_a_rule_whose_steps_outlast_the_follow_up_time_is_refused(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    account = await connect(t, "simulated_email", f"rec-{uuid4().hex[:8]}")
    mail = await email_adaptation(t, test_db)
    steps = [email_step(mail, account, 1440), email_step(mail, account, 2880)]
    r = await t.call("marketer", "PUT", "/recovery-rule", {"steps": steps, "follow_up_hours": 24})
    assert r.status_code == 422, r.text
    assert "never be sent" in r.text


async def test_an_imported_order_finishes_its_checkout_at_once(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    shop = Shop(client, t.org, t.brand, t.subs["owner"], t.subs["marketer"])
    batch = [checkout("CO-P", None, ago(2)) | {"customer": {"id": "cust-P"}}]
    assert (await shop.send(await shop.issue(), "checkouts", {"checkouts": batch})).status_code
    when = (NOW - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    csv = f"order_id,ordered_at,currency,value,customer_id\nT5-CSV-1,{when},INR,18500.00,cust-P\n"
    r = await t.call("owner", "POST", "/orders/import", {"kind": "orders", "csv": csv})
    assert (r.status_code, r.json()["created"]) == (200, 1), r.text
    [co] = (await t.call("viewer", "GET", "/checkouts")).json()
    assert co["status"] == "recovered"
