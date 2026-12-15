"""What a paid campaign spent, day by day (backlog 7.4.5, read side of 7.1.3): the days the
platform reported, each estimated until it stops revising it; nothing before the launch; a
day not read is missing, never zero; another brand sees nothing."""

from collections.abc import AsyncIterator
from datetime import date, timedelta

import pytest
from httpx import AsyncClient

from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_ad_launch import attempt, budget, drafted, launched
from tests.test_ad_outcomes import sync_until
from tests.test_calendar import Team, team

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def test_a_campaign_s_spend_is_shown_day_by_day_with_its_kind(
    t: Team,
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await budget(t, test_db)
    account, c = await drafted(t, test_db)
    path = f"/ad-campaigns/{c['id']}/spend"
    before = await t.call("viewer", "GET", path)
    assert before.status_code == 200, before.text
    assert before.json() | {"days": []} == {
        "currency": "INR",
        "estimated_minor": 0,
        "confirmed_minor": 0,
        "spent_minor": 0,
        "most_minor": 250_000 * 14,
        "data_realm": "demo",
        "last_read_at": None,
        "days": [],
    }
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, s3_store, c) == "active"

    first = date.fromisoformat(c["first_day"])
    await sync_until(t, test_db, s3_store, account, first, first + timedelta(days=6), monkeypatch)
    out = (await t.call("viewer", "GET", path)).json()
    days = out["days"]
    assert [d["day"] for d in days] == [(first + timedelta(days=n)).isoformat() for n in range(6)]
    # The platform still revises its newest days: those are estimates.
    kinds = [d["kind"] for d in days]
    assert kinds[0] == "confirmed"
    assert kinds[-1] == "estimated"
    assert kinds == sorted(kinds)  # confirmed first, then estimated
    assert out["spent_minor"] == sum(d["amount_minor"] for d in days)
    assert out["estimated_minor"] == sum(
        d["amount_minor"] for d in days if d["kind"] == "estimated"
    )
    assert out["last_read_at"] is not None

    other = await team(client, test_db)
    assert (await other.call("viewer", "GET", path)).status_code == 404
