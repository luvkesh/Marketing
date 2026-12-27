"""The weekly marketing review (backlog H.5.1, H.5.2, H.5.4): last whole week against the
week before, every number a MetricValue (missing is unavailable, never zero), at most three
actions each resting on a fact, once per brand and week, and a scheduled task kind."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient

from mos.core.storage import S3ObjectStore
from mos.marketing_review import service
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_commerce_ingest import Shop, order
from tests.test_recovery import checkout
from tests.test_scheduled_tasks import due_since, run_due

WEEK = service.Week(date(2026, 12, 7), date(2026, 12, 13))


def mv(value: str | None) -> dict[str, Any]:
    status = "ok" if value is not None else "unavailable"
    return {"status": status, "value": value}


def kpi_fact(key: str, pct: str | None, higher: bool = True) -> dict[str, Any]:
    return {
        "key": f"kpi:{key}",
        "kind": "kpi",
        "label": key.upper(),
        "higher_is_better": higher,
        "change": mv(pct),
    }


def count_fact(key: str, n: int, **extra: Any) -> dict[str, Any]:
    return {"key": key, "kind": "count", "label": key, "now": mv(str(n)), **extra}


def test_the_week_is_the_last_whole_monday_to_sunday() -> None:
    assert service.last_week(date(2026, 12, 17)) == WEEK
    assert service.last_week(date(2026, 12, 14)) == WEEK
    assert service.last_week(date(2026, 12, 13)).start == date(2026, 11, 30)
    assert WEEK.before == service.Week(date(2026, 11, 30), date(2026, 12, 6))


def test_a_change_needs_both_weeks_and_a_week_before_that_is_not_zero() -> None:
    assert service.change_pct(mv("75"), mv("100")) == (Decimal("-25.0"), None)
    assert service.change_pct(mv("1"), mv("3")) == (Decimal("-66.7"), None)
    assert service.change_pct(mv("5"), mv("0")) == (None, "the week before was zero")
    assert service.change_pct(mv(None), mv("3")) == (None, "a week has no value")


def test_at_most_three_actions_ranked_by_urgency_each_resting_on_a_fact() -> None:
    facts = [
        kpi_fact("impressions", "-30.0"),
        kpi_fact("ctr", "-10.0"),
        kpi_fact("cpa", "40.0", higher=False),
        kpi_fact("cpc", "-50.0", higher=False),  # cheaper clicks: good news
        count_fact("approvals_waiting", 2, expires_within_a_day=True),
        count_fact("open_checkouts", 4, recovery=None, recovery_paused_reason=None),
        count_fact("new_ideas", 3),
    ]
    found = service.candidates(facts, ("idea-1", "Monsoon getaways"))
    keys = {a.key for a in found}
    assert keys == {
        "decide_approvals",
        "look_into:kpi:impressions",
        "look_into:kpi:cpa",
        "start_recovery",
        "plan_idea",
    }
    top = service.top_three(found)
    assert [a.key for a in top] == [
        "decide_approvals",
        "look_into:kpi:cpa",
        "look_into:kpi:impressions",
    ]
    assert all(a.facts for a in top)
    # No fact about ideas: the idea is never listed, whatever is passed.
    without = service.candidates([f for f in facts if f["key"] != "new_ideas"], ("i", "x"))
    assert "plan_idea" not in {a.key for a in without}
    paused = service.candidates(
        [count_fact("open_checkouts", 2, recovery="paused", recovery_paused_reason="Lost.")],
        None,
    )
    assert [(a.key, a.urgency) for a in paused] == [("resume_recovery", 2)]


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def at(day: date, zone: ZoneInfo) -> str:
    return datetime.combine(day, time(12), zone).isoformat()


@pytest.mark.integration
async def test_a_review_is_made_once_a_week_from_facts_and_by_its_scheduled_task(
    client: AsyncClient, t: Team
) -> None:
    brand = (await t.call("viewer", "GET", "")).json()
    zone = ZoneInfo(brand["timezone"])
    week = service.last_week(datetime.now(UTC).astimezone(zone).date())
    shop = Shop(client, t.org, t.brand, t.subs["owner"], t.subs["marketer"])
    key = await shop.issue()
    orders = [
        order("W1", ordered_at=at(week.start, zone), value_minor=100_000),
        order("B1", ordered_at=at(week.before.start, zone), value_minor=300_000),
        order("B2", ordered_at=at(week.before.end, zone), value_minor=100_000),
    ]
    assert (await shop.send(key, "orders", {"orders": orders})).status_code == 200
    started = [checkout("CO-1", "a@example.test", at(week.end, zone))]
    assert (await shop.send(key, "checkouts", {"checkouts": started})).status_code == 200

    r = await t.call("viewer", "POST", "/weekly-reviews", {})
    assert r.status_code == 201, r.text
    review = r.json()
    assert (review["week_start"], review["week_end"]) == (
        week.start.isoformat(),
        week.end.isoformat(),
    )
    facts = {f["key"]: f for f in review["facts"]}
    kpis = [f for f in review["facts"] if f["kind"] == "kpi"]
    assert kpis, review["facts"]
    # No observations: unavailable with a reason, never zero.
    assert all(f["this_week"]["status"] == "unavailable" for f in kpis)
    assert all(f["change"]["reason"] == "a week has no value" for f in kpis)
    sales = facts["orders:INR"]
    assert (sales["this_week"]["value"], sales["week_before"]["value"]) == ("1", "2")
    assert (sales["value_this_week"]["value"], sales["value_this_week"]["currency"]) == (
        "1000.00",
        "INR",
    )
    assert sales["change"]["value"] == "-75.0"
    assert sales["change"]["classification"] == "calculated"
    # No spend reported in either week: unavailable with a reason, never left out or zero.
    spent = facts["spend:INR"]
    assert [spent[w]["status"] for w in ("this_week", "week_before")] == ["unavailable"] * 2
    assert spent["this_week"]["reason"] == "no spend was reported for this week"
    assert spent["change"]["reason"] == "a week has no value"
    assert facts["open_checkouts"]["now"]["value"] == "1"
    actions = [a["key"] for a in review["actions"]]
    assert actions == ["look_into:orders:INR", "start_recovery"]
    assert review["actions"][0]["page"] == "sales"

    again = await t.call("viewer", "POST", "/weekly-reviews", {})
    assert (again.status_code, again.json()["id"]) == (200, review["id"])
    listed = (await t.call("viewer", "GET", "/weekly-reviews")).json()
    assert [x["id"] for x in listed] == [review["id"]]

    task = await t.made(
        "viewer",
        "POST",
        "/scheduled-tasks",
        {
            "kind": "weekly_review",
            "params": {},
            "cadence": "weekly",
            "weekday": 1,
            "time_of_day": "09:00",
        },
    )
    assert task["title"] == "Weekly marketing review"
    ran = await t.call("viewer", "POST", f"/scheduled-tasks/{task['id']}/run")
    assert ran.status_code == 201, ran.text
    run = ran.json()
    assert (run["status"], run["result_ref_type"], run["result_ref_id"]) == (
        "succeeded",
        "marketing_review",
        review["id"],
    )
    assert "already made" in run["result"]


async def test_a_late_scheduled_review_covers_the_week_before_its_own_due_day(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    """A run caught up late (or in a task zone that differs from the brand's) reviews the
    week before the day it was due, not the week before today."""
    task = await t.made(
        "viewer",
        "POST",
        "/scheduled-tasks",
        {
            "kind": "weekly_review",
            "params": {},
            "cadence": "weekly",
            "weekday": 1,
            "time_of_day": "09:00",
        },
    )
    due = await due_since(test_db, task["id"], 14)  # a Monday 7 to 14 days ago
    (run,) = await run_due(test_db, {"org": t.org})
    assert run.status == "succeeded", run.result
    due_day = due.astimezone(ZoneInfo(task["timezone"])).date()  # its own due day
    week = service.last_week(due_day)
    (review,) = (await t.call("viewer", "GET", "/weekly-reviews")).json()
    assert (review["week_start"], review["week_end"]) == (
        week.start.isoformat(),
        week.end.isoformat(),
    )
    zone = ZoneInfo(task["timezone"])
    assert week != service.last_week(datetime.now(UTC).astimezone(zone).date())
