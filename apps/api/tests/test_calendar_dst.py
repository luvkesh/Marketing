"""A planned time the clocks skip is refused in plain words; one that happens twice is the
first of the two (D13)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.core.errors import ProblemError
from mos.planning.calendar import planned_instant, skipped_time
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import team

NY = ZoneInfo("America/New_York")


def test_a_skipped_time_is_refused_with_a_time_that_exists() -> None:
    reason = skipped_time(datetime(2027, 3, 14, 2, 30), NY)
    assert reason is not None
    assert "02:30 doesn't happen on 14 March 2027 in America/New_York" in reason
    assert "such as 03:30" in reason
    with pytest.raises(ProblemError) as caught:
        planned_instant(datetime(2027, 3, 14, 2, 30), NY)
    assert caught.value.code == "time_does_not_exist"


def test_ordinary_and_repeated_times_are_kept() -> None:
    assert skipped_time(datetime(2027, 3, 14, 3, 30), NY) is None
    assert planned_instant(datetime(2027, 3, 14, 3, 30), NY) == datetime(
        2027, 3, 14, 7, 30, tzinfo=UTC
    )
    # 01:30 on 7 November 2027 happens twice: the first, still on daylight time (UTC-4).
    assert planned_instant(datetime(2027, 11, 7, 1, 30), NY) == datetime(
        2027, 11, 7, 5, 30, tzinfo=UTC
    )
    assert skipped_time(datetime(2027, 3, 14, 2, 30), ZoneInfo("Asia/Kolkata")) is None


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.mark.integration
async def test_the_calendar_refuses_a_time_the_clocks_skip(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE brand SET timezone = 'America/New_York' WHERE id = :b"), {"b": t.brand}
        )
    r = await t.plan(planned_local="2027-03-14T02:30:00")
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "time_does_not_exist"
    assert "clocks go forward" in r.json()["title"]
    r = await t.plan(planned_local="2027-03-14T03:30:00")
    assert r.status_code == 201, r.text
