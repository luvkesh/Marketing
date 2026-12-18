"""Abandoned booking recovery (backlog H.3.1 to H.3.3): checkouts in, the rule, follow-ups
planned once each, only to contacts who agreed, and cancelled when the booking is made."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient

from mos.core.storage import S3ObjectStore
from mos.recovery import service
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_commerce_ingest import Shop, order
from tests.test_email_campaigns import contact, email_adaptation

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
    steps = [
        {"delay_minutes": 60, "channel": "email", "adaptation_id": mail["id"]},
        {"delay_minutes": 1440, "channel": "email", "adaptation_id": mail["id"]},
    ]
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
