"""Budgets (backlog 7.1.1): set by people only. Making one, raising it, making it soft,
unprotecting or retiring it is the owner's with a recent second factor; lowering it or
making it stricter is any governance manager's; every change is a version with a revision
and an audit event; members see the budgets of their brands; the windows a limit applies
to are calendar periods in the budget's time zone, cut to its days."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from mos.audit.models import AuditEvent
from mos.budget import periods
from mos.budget.periods import Window
from mos.core.db import OrgContext, tenant_session
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@dataclass
class Org:
    client: AsyncClient
    id: str
    brand: str
    subs: dict[str, str]

    @property
    def base(self) -> str:
        return f"/api/v1/orgs/{self.id}"

    async def call(
        self, who: str, method: str, path: str, body: Any = None, *, mfa: bool = False
    ) -> Response:
        return await self.client.request(
            method, f"{self.base}{path}", json=body, headers=auth(self.subs[who], mfa=mfa)
        )

    async def owner(self, method: str, path: str, body: Any = None) -> dict[str, Any]:
        """The owner, signed in just now with a second factor."""
        r = await self.call("owner", method, path, body, mfa=True)
        assert r.status_code in (200, 201), r.text
        out: dict[str, Any] = r.json()
        return out


async def org(client: AsyncClient, test_db: DbHandles) -> Org:
    owner = new_sub()
    made = await new_org(client, owner)
    brand = await first_brand(client, owner, made["id"])
    owner_id = await user_id_of(client, owner)
    subs = {"owner": owner}
    for role in ("admin", "marketer", "viewer"):
        subs[role], _ = await add_member(test_db, UUID(made["id"]), owner_id, role)
    return Org(client, made["id"], brand, subs)


def problem(r: Response) -> tuple[int, str]:
    return r.status_code, r.json().get("code", "")


MONTHLY = {
    "name": "Paid media, monthly",
    "period": "month",
    "starts_on": "2027-01-01",
    "limit_minor": 50_000_000,  # INR 5,00,000.00
    "currency": "INR",
}


async def audit_actions(o: Org, test_db: DbHandles) -> list[str]:
    ctx = OrgContext(UUID(o.id), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.action.like("budget.%"))
            .order_by(AuditEvent.seq)
        )
        return list(rows)


# --- windows -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("period", "day", "window"),
    [
        ("day", date(2027, 3, 31), Window(date(2027, 3, 31), date(2027, 4, 1))),
        # Weeks start on Monday: 2027-03-31 is a Wednesday.
        ("week", date(2027, 3, 31), Window(date(2027, 3, 29), date(2027, 4, 5))),
        ("month", date(2027, 2, 14), Window(date(2027, 2, 1), date(2027, 3, 1))),
        ("month", date(2027, 12, 31), Window(date(2027, 12, 1), date(2028, 1, 1))),
        ("quarter", date(2027, 5, 9), Window(date(2027, 4, 1), date(2027, 7, 1))),
        ("quarter", date(2027, 11, 9), Window(date(2027, 10, 1), date(2028, 1, 1))),
        ("year", date(2027, 6, 1), Window(date(2027, 1, 1), date(2028, 1, 1))),
    ],
)
def test_a_calendar_period_holds_its_day(period: str, day: date, window: Window) -> None:
    assert periods.containing(period, date(2020, 1, 1), None, day) == window


def test_windows_are_cut_to_the_budgets_days() -> None:
    # A monthly budget from the 10th of March to the 20th of May.
    first, last = date(2027, 3, 10), date(2027, 5, 20)
    assert periods.containing("month", first, last, date(2027, 3, 9)) is None
    assert periods.containing("month", first, last, date(2027, 3, 10)) == Window(
        first, date(2027, 4, 1)
    )
    assert periods.containing("month", first, last, date(2027, 5, 20)) == Window(
        date(2027, 5, 1), date(2027, 5, 21)
    )
    assert periods.containing("month", first, last, date(2027, 5, 21)) is None
    assert periods.containing("total", first, last, date(2027, 4, 2)) == Window(
        first, date(2027, 5, 21)
    )
    with pytest.raises(ValueError, match="last day"):
        periods.containing("total", first, None, date(2027, 4, 2))


def test_a_spend_falls_in_every_window_it_shares_a_day_with() -> None:
    spend = (date(2027, 1, 25), date(2027, 3, 3))  # 25 January to 2 March
    months = list(periods.overlapping("month", date(2027, 1, 1), None, *spend))
    assert months == [
        Window(date(2027, 1, 1), date(2027, 2, 1)),
        Window(date(2027, 2, 1), date(2027, 3, 1)),
        Window(date(2027, 3, 1), date(2027, 4, 1)),
    ]
    assert [w.days for w in months] == [31, 28, 31]
    # Before the budget starts nothing counts; after it ends neither.
    assert list(periods.overlapping("day", date(2027, 3, 1), date(2027, 3, 2), *spend)) == [
        Window(date(2027, 3, 1), date(2027, 3, 2)),
        Window(date(2027, 3, 2), date(2027, 3, 3)),
    ]
    assert list(periods.overlapping("year", date(2028, 1, 1), None, *spend)) == []


@pytest.mark.parametrize("zone", ["Asia/Kolkata", "UTC", "America/New_York"])
def test_known_time_zones_pass(zone: str) -> None:
    assert periods.check_time_zone(zone) == zone


@pytest.mark.parametrize("zone", ["Mars/Olympus", "", "../etc/passwd", "/etc/localtime"])
def test_unknown_time_zones_are_refused(zone: str) -> None:
    with pytest.raises(ValueError, match="unknown time zone"):
        periods.check_time_zone(zone)


# --- over the API --------------------------------------------------------------------------


@pytest.mark.integration
async def test_only_an_owner_with_a_second_factor_makes_a_budget(
    client: AsyncClient, test_db: DbHandles
) -> None:
    o = await org(client, test_db)
    for who in ("admin", "marketer", "viewer"):
        assert problem(await o.call(who, "POST", "/budgets", MONTHLY, mfa=True))[0] == 403
    # The owner, without a recent second factor: refused, nothing kept.
    assert problem(await o.call("owner", "POST", "/budgets", MONTHLY))[0] == 401
    assert (await o.call("viewer", "GET", "/budgets")).json() == []

    b = await o.owner("POST", "/budgets", MONTHLY)
    assert (b["period"], b["limit_minor"], b["currency"]) == ("month", 50_000_000, "INR")
    assert (b["hard"], b["protected"], b["status"], b["version"]) == (True, False, "active", 1)
    assert b["time_zone"] == "Asia/Kolkata"
    assert b["brand_id"] is None
    listed = (await o.call("viewer", "GET", "/budgets")).json()
    assert [x["id"] for x in listed] == [b["id"]]
    assert (await o.call("marketer", "GET", f"/budgets/{b['id']}")).json() == b


@pytest.mark.integration
async def test_loosening_is_the_owners_and_tightening_any_governance_managers(
    client: AsyncClient, test_db: DbHandles
) -> None:
    o = await org(client, test_db)
    b = await o.owner("POST", "/budgets", {**MONTHLY, "note": "January plan"})
    path = f"/budgets/{b['id']}"

    # An admin lowers it and protects it: stricter, so no owner is needed.
    lower = {"version": 1, "limit_minor": 40_000_000, "protected": True, "note": "Q1 cut"}
    r = await o.call("admin", "PATCH", path, lower)
    assert r.status_code == 200, r.text
    assert (r.json()["limit_minor"], r.json()["protected"], r.json()["version"]) == (
        40_000_000,
        True,
        2,
    )
    # A marketer may do neither.
    assert problem(await o.call("marketer", "PATCH", path, {**lower, "version": 2}))[0] == 403

    # Raising it, making it soft or unprotecting it: the admin is refused even with a
    # second factor, the owner without one is challenged.
    for looser in ({"limit_minor": 60_000_000}, {"hard": False}, {"protected": False}):
        body = {"version": 2, **looser}
        assert problem(await o.call("admin", "PATCH", path, body, mfa=True)) == (403, "forbidden")
        assert problem(await o.call("owner", "PATCH", path, body))[0] == 401
    assert (await o.call("viewer", "GET", path)).json()["version"] == 2

    # A change made from an old read is refused.
    stale = await o.call("owner", "PATCH", path, {"version": 1, "name": "Paid"}, mfa=True)
    assert problem(stale) == (409, "version_conflict")
    assert stale.json()["detail"] == {"version": 2}

    raised = await o.owner("PATCH", path, {"version": 2, "limit_minor": 60_000_000})
    assert (raised["limit_minor"], raised["version"]) == (60_000_000, 3)
    # The same values again change nothing.
    same = await o.owner("PATCH", path, {"version": 3, "limit_minor": 60_000_000})
    assert same["version"] == 3

    # Retiring is the owner's too; then nothing changes it and it is listed only on asking.
    assert problem(await o.call("admin", "POST", f"{path}/retire", {"version": 3}))[0] == 403
    assert problem(await o.call("owner", "POST", f"{path}/retire", {"version": 3}))[0] == 401
    retired = await o.owner("POST", f"{path}/retire", {"version": 3, "note": "Plan ended"})
    assert (retired["status"], retired["version"]) == ("retired", 4)
    assert retired["retired_at"] is not None
    assert retired["retired_by"] == str(await user_id_of(client, o.subs["owner"]))
    again = await o.call("admin", "PATCH", path, {"version": 4, "limit_minor": 1})
    assert problem(again) == (409, "budget_retired")
    assert (await o.call("viewer", "GET", "/budgets")).json() == []
    shown = await o.client.get(f"{o.base}/budgets?status=all", headers=auth(o.subs["viewer"]))
    assert [x["status"] for x in shown.json()] == ["retired"]

    revisions = (await o.call("viewer", "GET", f"{path}/revisions")).json()
    assert [(r["version"], r["limit_minor"], r["loosened"], r["note"]) for r in revisions] == [
        (1, 50_000_000, True, "January plan"),
        (2, 40_000_000, False, "Q1 cut"),
        (3, 60_000_000, True, None),
        (4, 60_000_000, True, "Plan ended"),
    ]
    assert [r["status"] for r in revisions] == ["active", "active", "active", "retired"]
    assert await audit_actions(o, test_db) == [
        "budget.created",
        "budget.changed",
        "budget.changed",
        "budget.retired",
    ]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"period": "total"}, "invalid_budget"),  # a total budget needs its last day
        ({"ends_on": "2026-12-31"}, "invalid_budget"),  # before the first day
        ({"time_zone": "Mars/Olympus"}, "invalid_budget"),
        ({"campaign_id": str(uuid4())}, "invalid_budget"),  # a campaign is in a brand
        ({"currency": "inr"}, "validation_failed"),
        ({"limit_minor": 0}, "validation_failed"),
        ({"limit_minor": 10**16}, "validation_failed"),
        ({"period": "fortnight"}, "validation_failed"),
        ({"channel": "Meta Ads"}, "validation_failed"),
    ],
)
async def test_a_budget_that_cannot_be_read_one_way_is_refused(
    client: AsyncClient, test_db: DbHandles, change: dict[str, Any], code: str
) -> None:
    o = await org(client, test_db)
    r = await o.call("owner", "POST", "/budgets", {**MONTHLY, **change}, mfa=True)
    assert problem(r) == (422, code)


@pytest.mark.integration
async def test_brand_channel_and_campaign_budgets_stay_in_their_brand(
    client: AsyncClient, test_db: DbHandles
) -> None:
    o = await org(client, test_db)
    brand_base = f"/brands/{o.brand}"
    campaign = (
        await o.call(
            "marketer",
            "POST",
            f"{brand_base}/campaigns",
            {"name": "Monsoon", "campaign_type": "seasonal", "start_date": "2027-06-01"},
        )
    ).json()
    second = (await o.call("owner", "POST", "/brands", {"name": "Second"})).json()
    org_wide = await o.owner("POST", "/budgets", MONTHLY)
    meta = await o.owner(
        "POST",
        "/budgets",
        {
            **MONTHLY,
            "name": "Meta, daily",
            "brand_id": o.brand,
            "channel": "meta_ads",
            "period": "day",
            "limit_minor": 1_000_000,
        },
    )
    monsoon = await o.owner(
        "POST",
        "/budgets",
        {
            **MONTHLY,
            "name": "Monsoon total",
            "brand_id": o.brand,
            "campaign_id": campaign["id"],
            "period": "total",
            "starts_on": "2027-06-01",
            "ends_on": "2027-08-31",
        },
    )
    assert (meta["channel"], monsoon["campaign_id"]) == ("meta_ads", campaign["id"])
    # The campaign is not the second brand's, and another organization's brand is not here.
    elsewhere = await o.call(
        "owner",
        "POST",
        "/budgets",
        {**MONTHLY, "brand_id": second["id"], "campaign_id": campaign["id"]},
        mfa=True,
    )
    assert problem(elsewhere) == (404, "not_found")
    other = await org(client, test_db)
    theirs = await o.call(
        "owner", "POST", "/budgets", {**MONTHLY, "brand_id": other.brand}, mfa=True
    )
    assert problem(theirs) == (404, "not_found")

    # The second brand is bound by the organization's budget only.
    for_second = await o.client.get(
        f"{o.base}/budgets", params={"brand_id": second["id"]}, headers=auth(o.subs["viewer"])
    )
    assert [b["id"] for b in for_second.json()] == [org_wide["id"]]
    # A member of the second brand only does not see the first brand's budgets.
    owner_id = await user_id_of(client, o.subs["owner"])
    scoped, _ = await add_member(test_db, UUID(o.id), owner_id, "viewer", [UUID(second["id"])])
    seen = await o.client.get(f"{o.base}/budgets", headers=auth(scoped))
    assert [b["id"] for b in seen.json()] == [org_wide["id"]]
    hidden = await o.client.get(f"{o.base}/budgets/{meta['id']}", headers=auth(scoped))
    assert problem(hidden) == (404, "not_found")


@pytest.mark.integration
async def test_budgets_are_kept_to_their_organization(
    client: AsyncClient, test_db: DbHandles
) -> None:
    o = await org(client, test_db)
    b = await o.owner("POST", "/budgets", MONTHLY)
    other = await org(client, test_db)
    assert problem(await other.call("owner", "GET", f"/budgets/{b['id']}")) == (404, "not_found")
    assert (await other.call("owner", "GET", "/budgets")).json() == []
    change = await other.call(
        "owner", "PATCH", f"/budgets/{b['id']}", {"version": 1, "limit_minor": 1}, mfa=True
    )
    assert problem(change) == (404, "not_found")
    assert problem(await other.call("owner", "GET", f"/budgets/{b['id']}/revisions")) == (
        404,
        "not_found",
    )
    # Not a member here at all.
    outside = await client.get(f"{o.base}/budgets", headers=auth(other.subs["owner"]))
    assert outside.status_code in (403, 404)


@pytest.mark.integration
async def test_the_database_keeps_budgets_and_their_revisions(
    client: AsyncClient, test_db: DbHandles
) -> None:
    o = await org(client, test_db)
    b = await o.owner("POST", "/budgets", MONTHLY)
    ctx = OrgContext(UUID(o.id), "system", None)
    for statement in (
        "DELETE FROM budget WHERE id = :id",
        "UPDATE budget_revision SET limit_minor = 1 WHERE budget_id = :id",
        "DELETE FROM budget_revision WHERE budget_id = :id",
        "UPDATE budget SET limit_minor = 0 WHERE id = :id",
        "UPDATE budget SET status = 'retired' WHERE id = :id",
        "UPDATE budget SET period = 'total' WHERE id = :id",
    ):
        with pytest.raises(DBAPIError) as refused:
            async with tenant_session(ctx, test_db.app_maker) as session:
                await session.execute(text(statement), {"id": b["id"]})
        message = str(refused.value)
        assert "permission denied" in message or "violates check constraint" in message


@pytest.mark.integration
async def test_a_budget_says_how_fast_it_is_being_used(
    client: AsyncClient, test_db: DbHandles
) -> None:
    o = await org(client, test_db)
    b = await o.owner("POST", "/budgets", MONTHLY)
    pace = b["pace"]
    # Nothing is held or spent yet: no forecast is made from nothing.
    assert pace["classification"] == "forecast"
    assert pace["status"] in ("nothing_used", "not_started")
    assert (pace["used_percent"], pace["threshold"]) == (0, None)
    assert pace["runs_out_on"] is None
    assert pace["projected_used_minor"] is None
    assert pace["days_total"] >= 28
    # Another organization sees neither the budget nor its pace.
    other = await org(client, test_db)
    assert (await other.call("owner", "GET", f"/budgets/{b['id']}")).status_code == 404

    retired = await o.owner("POST", f"/budgets/{b['id']}/retire", {"version": 1, "note": "done"})
    assert (retired["current"], retired["pace"]) == (None, None)
