"""Lead scores (backlog EG.5): ``lead-score@1`` gives points for sign-ups, WhatsApp
messages and broadcast reads, halved every 30 days and capped per kind; a contact with
nothing counted has no score rather than zero; scores are people's details, kept from
viewers and other organizations."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient

from mos.core.storage import S3ObjectStore
from mos.leads import scoring
from mos.leads.scoring import Fact
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_publications import connect
from tests.test_whatsapp_inbox import inbox_of, read

NOW = datetime(2027, 3, 1, 12, tzinfo=UTC)


def days_ago(n: float) -> datetime:
    return NOW - timedelta(days=n)


def test_points_halve_every_30_days_and_each_kind_is_capped() -> None:
    assert scoring.decay(20, days_ago(0), NOW) == Decimal("20.00")
    assert scoring.decay(20, days_ago(30), NOW) == Decimal("10.00")
    assert scoring.decay(20, days_ago(60), NOW) == Decimal("5.00")

    # Five WhatsApp messages today: only the newest three count (45), plus a form sign-up.
    facts = [Fact("whatsapp_message", days_ago(i / 10)) for i in range(5)]
    result = scoring.score([*facts, Fact("form_signup", days_ago(0))], NOW)
    assert [c.kind for c in result.counted].count("whatsapp_message") == 3
    assert result.value == 65
    assert result.band == "hot"
    assert result.last_activity == days_ago(0)

    # Never above 100.
    many = [
        Fact("double_opt_in", NOW),
        Fact("form_signup", NOW),
        *[Fact("whatsapp_message", NOW) for _ in range(3)],
        *[Fact("broadcast_read", NOW) for _ in range(4)],
    ]
    assert scoring.score(many, NOW).value == 100

    assert scoring.score([Fact("broadcast_read", days_ago(1))], NOW).band == "cool"
    assert scoring.score([Fact("double_opt_in", NOW)], NOW).band == "warm"


def test_no_activity_in_180_days_is_no_score_not_zero() -> None:
    old = scoring.score([Fact("double_opt_in", days_ago(181))], NOW)
    assert (old.value, old.band, old.counted) == (None, None, [])
    assert old.reason is not None
    assert scoring.score([], NOW).value is None


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def opt_in(method: str, when: datetime) -> dict[str, Any]:
    return {
        "channel": "email",
        "status": "opted_in",
        "method": method,
        "evidence": "Newsletter box on the checkout page",
        "notice_version": "privacy-2026-01",
        "occurred_at": when.isoformat(),
    }


@pytest.mark.integration
async def test_contacts_are_ranked_by_what_they_did(t: Team) -> None:
    now = datetime.now(UTC)
    meera = await t.made(
        "marketer",
        "POST",
        "/contacts",
        {"email": "meera@example.com", "name": "Meera", "consent": [opt_in("form", now)]},
    )
    old = await t.made(
        "marketer",
        "POST",
        "/contacts",
        {
            "email": "kabir@example.com",
            "name": "Kabir",
            "consent": [opt_in("double_opt_in", now - timedelta(days=30))],
        },
    )
    quiet = await t.made("marketer", "POST", "/contacts", {"email": "quiet@example.com"})

    # A WhatsApp question makes a contact and counts; the other customer's STOP does not.
    account = await connect(t, "simulated_whatsapp", f"waba-{uuid4().hex[:8]}")
    await read(t, account)
    messages = await inbox_of(t)
    asha_id = messages["Do you have fares to Shimla this weekend?"]["contact_id"]
    stopped_id = messages["STOP"]["contact_id"]

    assert problem(await t.call("viewer", "GET", "/leads")) == (403, "forbidden")
    r = await t.call("marketer", "GET", "/leads")
    assert r.status_code == 200, r.text
    leads = r.json()
    by_id = {lead["contact_id"]: lead for lead in leads}
    assert {meera["id"], asha_id, old["id"]} <= set(by_id)
    assert not {quiet["id"], stopped_id} & set(by_id)
    assert [lead["contact_id"] for lead in leads][:1] == [meera["id"]]  # 20 today
    assert by_id[meera["id"]]["score"]["value"] == "20"
    assert by_id[meera["id"]]["score"]["classification"] == "calculated"
    assert by_id[meera["id"]]["facts"][0]["label"] == "Signed up through a form"
    assert by_id[old["id"]]["score"]["value"] == "15"  # 30 points, 30 days ago
    assert by_id[asha_id]["facts"][0]["kind"] == "whatsapp_message"
    assert by_id[asha_id]["data_realm"] == "demo"

    none = await t.made("marketer", "GET", f"/leads/{quiet['id']}", None)
    assert none["score"]["status"] == "unavailable"
    assert none["score"]["value"] is None
    assert none["band"] is None
    assert "not tracked" in none["not_counted"]
    assert problem(await t.call("marketer", "GET", f"/leads/{uuid4()}")) == (404, "not_found")
