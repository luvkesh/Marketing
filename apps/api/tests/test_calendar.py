"""The content calendar (backlog 3.5.1): every entry links to an objective and a KPI (P3 exit
3); every change is a revision naming a person or an agent execution, append-only (P3 exit
4); times are planned in the brand's time zone; entries stay inside their organization and
brand."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.agents.models import AgentExecution
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.planning import calendar as svc
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of

pytestmark = pytest.mark.integration

PILLARS = [
    {"key": "destinations", "name": "Destinations", "mix_target_pct": 60},
    {"key": "travel_tips", "name": "Travel tips", "mix_target_pct": 40},
]


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


class Team:
    def __init__(self, client: AsyncClient, org: str, brand: str, **subs: str) -> None:
        self.client, self.org, self.brand = client, org, brand
        self.base = f"/api/v1/orgs/{org}/brands/{brand}"
        self.subs = subs
        self.objective = ""
        # Set by ``team``: for steps the API tests stand in for (the QA team's workflow).
        self.maker: async_sessionmaker[AsyncSession] | None = None

    async def call(self, who: str, method: str, path: str, body: Any = None) -> Response:
        return await self.client.request(
            method, f"{self.base}{path}", json=body, headers=auth(self.subs[who])
        )

    async def made(self, who: str, method: str, path: str, body: Any) -> dict[str, Any]:
        r = await self.call(who, method, path, body)
        assert r.status_code in (200, 201), r.text
        out: dict[str, Any] = r.json()
        return out

    async def plan(self, **fields: Any) -> Response:
        body = {
            "topic": "Monsoon hill-station guide",
            "objective_id": self.objective,
            "kpi_key": "engaged_sessions",
            "channel": "instagram",
            "format": "carousel",
            "planned_local": "2027-01-05T10:00:00",
            **fields,
        }
        return await self.call("marketer", "POST", "/calendar-entries", body)

    async def move(self, entry: dict[str, Any], status: str, reason: str | None = None) -> Response:
        body = {"version": entry["version"], "status": status, "reason": reason}
        return await self.call("marketer", "POST", f"/calendar-entries/{entry['id']}/status", body)


async def team(client: AsyncClient, test_db: DbHandles) -> Team:
    owner = new_sub()
    org = await new_org(client, owner)
    brand = await first_brand(client, owner, org["id"])
    owner_id = await user_id_of(client, owner)
    subs = {"owner": owner}
    for role in ("marketer", "approver", "viewer"):
        subs[role], _ = await add_member(test_db, UUID(org["id"]), owner_id, role)
    t = Team(client, org["id"], brand, **subs)
    t.maker = test_db.app_maker
    goal = await t.made(
        "owner",
        "POST",
        "/objectives",
        {
            "name": "Revenue",
            "category": "sales",
            "priority": 1,
            "timeframe_start": "2027-01-01",
            "timeframe_end": "2027-12-31",
        },
    )
    t.objective = goal["id"]
    return t


async def approved_strategy(t: Team, start: str, end: str) -> dict[str, Any]:
    body = {"period_start": start, "period_end": end, "title": "Plan", "summary": "s"}
    made = await t.made("marketer", "POST", "/strategies", {**body, "pillars": PILLARS})
    await t.made("marketer", "POST", f"/strategies/{made['id']}/status", {"status": "in_review"})
    return await t.made(
        "approver", "POST", f"/strategies/{made['id']}/status", {"status": "approved"}
    )


def problem(r: Response) -> tuple[int, str]:
    return r.status_code, r.json().get("code", "")


async def test_an_entry_links_an_objective_and_a_kpi_and_is_planned_in_brand_time(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    strategy = await approved_strategy(t, "2027-01-01", "2027-03-31")
    campaign = await t.made(
        "marketer",
        "POST",
        "/campaigns",
        {
            "name": "Monsoon",
            "campaign_type": "seasonal",
            "start_date": "2027-01-01",
            "end_date": "2027-01-31",
        },
    )
    segment = await t.made(
        "marketer", "POST", "/audiences", {"name": "Weekend explorers", "rules": {}}
    )
    made = await t.plan(
        campaign_id=campaign["id"],
        pillar_key="destinations",
        audience_segment_id=segment["id"],
        brief="Five hill stations within a day's drive of Mumbai.",
        note="From the January plan.",
    )
    assert made.status_code == 201, made.text
    entry = made.json()
    # 10:00 in Asia/Kolkata (the brand's default zone) is 04:30 UTC.
    assert entry["planned_local"] == "2027-01-05T10:00:00"
    assert datetime.fromisoformat(entry["planned_at"]) == datetime(2027, 1, 5, 4, 30, tzinfo=UTC)
    assert (entry["timezone"], entry["status"], entry["version"]) == ("Asia/Kolkata", "planned", 1)
    assert (entry["strategy_id"], entry["data_realm"]) == (strategy["id"], "live")

    revisions = (await t.call("viewer", "GET", f"/calendar-entries/{entry['id']}/revisions")).json()
    assert len(revisions) == 1
    first = revisions[0]
    assert (first["change"], first["version"], first["before"], first["reason"]) == (
        "created",
        1,
        None,
        "From the January plan.",
    )
    assert first["actor_type"] == "user"
    assert first["user_id"] == str(await user_id_of(client, t.subs["marketer"]))
    assert first["after"]["kpi_key"] == "engaged_sessions"

    # Every entry serves an objective and is judged by a registry KPI.
    no_objective = await t.call(
        "marketer",
        "POST",
        "/calendar-entries",
        {
            "topic": "x",
            "kpi_key": "roas",
            "channel": "instagram",
            "format": "post",
            "planned_local": "2027-01-06T10:00:00",
        },
    )
    assert problem(no_objective) == (422, "validation_failed")
    assert problem(await t.plan(kpi_key="happiness")) == (422, "unknown_kpi")
    assert problem(await t.plan(channel="tiktok")) == (422, "unknown_channel")
    assert problem(await t.plan(format="newsletter")) == (422, "format_not_for_channel")
    assert problem(await t.plan(planned_local="2027-01-05T10:00:00+05:30")) == (
        422,
        "validation_failed",
    )
    # Links must fit: the pillar's strategy covers the day, the campaign's dates include it.
    assert problem(await t.plan(pillar_key="pilgrimages")) == (422, "pillar_not_in_strategy")
    assert problem(
        await t.plan(pillar_key="destinations", planned_local="2027-04-02T10:00:00")
    ) == (
        422,
        "pillar_not_in_strategy",
    )
    assert problem(
        await t.plan(campaign_id=campaign["id"], planned_local="2027-02-01T09:00:00")
    ) == (422, "outside_campaign_dates")
    paused = await t.made(
        "owner",
        "PUT",
        f"/objectives/{t.objective}",
        {
            "name": "Revenue",
            "category": "sales",
            "priority": 1,
            "timeframe_start": "2027-01-01",
            "timeframe_end": "2027-12-31",
            "status": "paused",
        },
    )
    assert paused["status"] == "paused"
    assert problem(await t.plan()) == (422, "objective_not_active")


async def test_every_change_is_a_revision_with_a_reason(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    entry = (await t.plan()).json()
    path = f"/calendar-entries/{entry['id']}"

    no_reason = await t.call("marketer", "PATCH", path, {"version": 1, "topic": "New"})
    assert problem(no_reason) == (422, "validation_failed")
    moved = await t.call(
        "marketer",
        "PATCH",
        path,
        {"version": 1, "planned_local": "2027-01-07T18:30:00", "reason": "Weekend reach is higher"},
    )
    assert moved.status_code == 200, moved.text
    assert (moved.json()["version"], moved.json()["planned_local"]) == (2, "2027-01-07T18:30:00")
    # A change made on an old version is refused, so nobody overwrites anyone.
    stale = await t.call("marketer", "PATCH", path, {"version": 1, "topic": "x", "reason": "Old"})
    assert problem(stale) == (409, "concurrent_change")
    same = await t.call(
        "marketer", "PATCH", path, {"version": 2, "topic": entry["topic"], "reason": "No-op"}
    )
    assert same.json()["version"] == 2

    v2 = moved.json()
    assert problem(await t.move(v2, "ready")) == (409, "invalid_transition")
    v3 = (await t.move(v2, "in_production")).json()
    assert problem(await t.move(v3, "cancelled")) == (422, "reason_required")
    v4 = (await t.move(v3, "cancelled", "Landslides closed the roads")).json()
    assert v4["status"] == "cancelled"
    locked = await t.call(
        "marketer", "PATCH", path, {"version": 4, "topic": "x", "reason": "Try anyway"}
    )
    assert problem(locked) == (409, "entry_cancelled")
    v5 = (await t.move(v4, "idea")).json()
    assert (v5["status"], v5["version"]) == ("idea", 5)

    history = (await t.call("viewer", "GET", f"{path}/revisions")).json()
    assert [(r["version"], r["change"]) for r in history] == [
        (1, "created"),
        (2, "edited"),
        (3, "status"),
        (4, "status"),
        (5, "status"),
    ]
    edit = history[1]
    assert edit["changed_fields"] == ["planned_at"]
    assert edit["reason"] == "Weekend reach is higher"
    assert edit["before"]["planned_at"] == "2027-01-05T04:30:00+00:00"
    assert edit["after"]["planned_at"] == "2027-01-07T13:00:00+00:00"
    assert (history[3]["before"]["status"], history[3]["after"]["status"]) == (
        "in_production",
        "cancelled",
    )
    assert history[3]["reason"] == "Landslides closed the roads"
    async with test_db.owner_engine.connect() as conn:
        actions = await conn.execute(
            text(
                "SELECT action FROM audit_event WHERE organization_id = :o AND entity_id = :e "
                "ORDER BY seq"
            ),
            {"o": t.org, "e": entry["id"]},
        )
        assert [a[0] for a in actions] == [
            "calendar.entry_created",
            "calendar.entry_edited",
            "calendar.entry_status_changed",
            "calendar.entry_status_changed",
            "calendar.entry_status_changed",
        ]

    # Revisions are append-only: the app cannot change or remove them.
    ctx = OrgContext(org_id=UUID(t.org), actor_type="system", actor_id=None)
    for statement in (
        "UPDATE calendar_entry_revision SET reason = 'x' WHERE entry_id = :e",
        "DELETE FROM calendar_entry_revision WHERE entry_id = :e",
        "DELETE FROM calendar_entry WHERE id = :e",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with tenant_session(ctx, test_db.app_maker) as session:
                await session.execute(text(statement), {"e": UUID(entry["id"])})


async def test_a_revision_names_a_person_or_an_agent_execution(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    entry = (await t.plan()).json()
    org, brand = UUID(t.org), UUID(t.brand)
    async with tenant_session(
        OrgContext(org_id=org, actor_type="system", actor_id=None), test_db.app_maker
    ) as session:
        run = AgentExecution(
            organization_id=org,
            brand_id=brand,
            agent_id="cmo.planner",
            agent_version=1,
            definition_hash="0" * 64,
            runtime_template="llm_structured",
            runtime_version=1,
            input_contract="cmo.plan_request@1",
            output_contract="cmo.monthly_plan@1",
            input_hash="1" * 64,
            status="succeeded",
            output={"ok": True},
            tool_calls=[],
            cost_nanos=0,
            cost_limit_nanos=500_000_000,
            currency="USD",
            over_limit=False,
            latency_ms=10,
            requested_by_type="workflow",
        )
        session.add(run)
        await session.flush()
        run_id = run.id

    agent = OrgContext(org_id=org, actor_type="agent", actor_id=run_id)
    async with tenant_session(agent, test_db.app_maker) as session:
        moved = await svc.move(
            session, agent, brand, UUID(entry["id"]), version=1, target="in_production", reason=None
        )
        assert moved.version == 2
    history = (await t.call("viewer", "GET", f"/calendar-entries/{entry['id']}/revisions")).json()
    assert (history[1]["actor_type"], history[1]["agent_execution_id"], history[1]["user_id"]) == (
        "agent",
        str(run_id),
        None,
    )

    # Nobody else changes the calendar.
    system = OrgContext(org_id=org, actor_type="system", actor_id=None)
    with pytest.raises(ProblemError, match="person or an agent"):
        async with tenant_session(system, test_db.app_maker) as session:
            await svc.move(
                session, system, brand, UUID(entry["id"]), version=2, target="ready", reason=None
            )
    # The database refuses a revision that names nobody.
    with pytest.raises(DBAPIError, match="names_its_actor"):
        async with tenant_session(system, test_db.app_maker) as session:
            await session.execute(
                text(
                    "INSERT INTO calendar_entry_revision (id, organization_id, brand_id, "
                    "entry_id, version, change, changed_fields, before, after, actor_type) "
                    "VALUES (gen_random_uuid(), :o, :b, :e, 9, 'status', '{}', '{}', '{}', 'user')"
                ),
                {"o": org, "b": brand, "e": UUID(entry["id"])},
            )


async def test_the_calendar_reads_by_day_in_brand_time(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    # 00:30 on 5 January in India is still 4 January in UTC.
    early = (await t.plan(topic="Early", planned_local="2027-01-05T00:30:00")).json()
    late = (
        await t.plan(
            topic="Late", planned_local="2027-01-05T23:30:00", channel="youtube", format="short"
        )
    ).json()
    await t.plan(topic="Next day", planned_local="2027-01-06T09:00:00")
    day = (await t.call("viewer", "GET", "/calendar-entries?from=2027-01-05&to=2027-01-05")).json()
    assert [e["topic"] for e in day] == ["Early", "Late"]
    assert (
        await t.call("viewer", "GET", "/calendar-entries?from=2027-01-04&to=2027-01-04")
    ).json() == []
    youtube = await t.call(
        "viewer", "GET", "/calendar-entries?from=2027-01-01&to=2027-01-31&channel=youtube"
    )
    assert [e["id"] for e in youtube.json()] == [late["id"]]
    await t.move(early, "cancelled", "Too early in the morning")
    planned = await t.call(
        "viewer", "GET", "/calendar-entries?from=2027-01-01&to=2027-01-31&status=planned"
    )
    assert [e["topic"] for e in planned.json()] == ["Late", "Next day"]
    backwards = await t.call("viewer", "GET", "/calendar-entries?from=2027-01-05&to=2027-01-01")
    assert problem(backwards) == (422, "invalid_period")
    long = await t.call("viewer", "GET", "/calendar-entries?from=2027-01-01&to=2028-12-31")
    assert problem(long) == (422, "range_too_long")
    channels = (await t.call("viewer", "GET", "/calendar-channels")).json()
    assert {"channel": "instagram", "formats": ["post", "carousel", "reel", "story"]} in channels
    assert "tiktok" not in [c["channel"] for c in channels]


async def test_day_counts_have_no_cap_and_follow_the_entry_day(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Bug t5-8: the list stops at a cap; the day counts count every entry (in SQL), on
    the day planned_local shows, so the page can say there are more and gaps stay right."""
    t = await team(client, test_db)
    for hour in ("00:30", "09:00", "23:30"):
        await t.plan(topic=f"At {hour}", planned_local=f"2027-01-05T{hour}:00")
    await t.plan(topic="YT", planned_local="2027-01-06T09:00:00", channel="youtube", format="short")
    days = await t.call("viewer", "GET", "/calendar-days?from=2027-01-01&to=2027-01-31")
    assert days.status_code == 200, days.text
    assert days.json() == [
        {"day": "2027-01-05", "channel": "instagram", "status": "planned", "entries": 3},
        {"day": "2027-01-06", "channel": "youtube", "status": "planned", "entries": 1},
    ]
    ctx = OrgContext(org_id=UUID(t.org), actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        first, last = date(2027, 1, 1), date(2027, 1, 31)
        few = await svc.entries(s, UUID(t.brand), start=first, end=last, limit=2)
    assert [e.topic for e in few] == ["At 00:30", "At 09:00"]
    outsider = new_sub()
    await new_org(client, outsider)
    r = await client.get(
        f"{t.base}/calendar-days?from=2027-01-01&to=2027-01-31", headers=auth(outsider)
    )
    assert r.status_code in (403, 404)


async def test_an_entry_stays_on_its_day_after_the_business_changes_zone(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Bug t1-05: an entry keeps the zone it was planned in. The range is read on the
    entry's own day, the day ``planned_local`` shows, so a zone change cannot drop it from
    both month grids or count it on a day outside the range asked."""
    t = await team(client, test_db)
    await t.plan(topic="Feb kickoff", planned_local="2027-02-01T02:00:00")  # 31 Jan 20:30Z
    await t.plan(topic="Jan close", planned_local="2027-01-31T09:00:00")
    r = await client.patch(
        f"/api/v1/orgs/{t.org}/brands/{t.brand}",
        json={"timezone": "Europe/London"},
        headers=auth(t.subs["owner"]),
    )
    assert r.status_code == 200, r.text
    feb_range, jan_range = "from=2027-02-01&to=2027-02-28", "from=2026-12-28&to=2027-01-31"
    feb = (await t.call("viewer", "GET", f"/calendar-entries?{feb_range}")).json()
    assert [(e["topic"], e["planned_local"]) for e in feb] == [
        ("Feb kickoff", "2027-02-01T02:00:00")
    ]
    jan = (await t.call("viewer", "GET", f"/calendar-entries?{jan_range}")).json()
    assert [e["topic"] for e in jan] == ["Jan close"]
    jan_days = (
        await t.call("viewer", "GET", "/calendar-days?from=2026-12-28&to=2027-01-31")
    ).json()
    assert [d["day"] for d in jan_days] == ["2027-01-31"]
    feb_days = (
        await t.call("viewer", "GET", "/calendar-days?from=2027-02-01&to=2027-02-28")
    ).json()
    assert [(d["day"], d["entries"]) for d in feb_days] == [("2027-02-01", 1)]


async def test_entries_stay_inside_their_organization_and_brand(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t, other = await team(client, test_db), await team(client, test_db)
    entry = (await t.plan()).json()
    foreign = await t.plan(objective_id=other.objective)
    assert problem(foreign) == (422, "objective_not_found")
    theirs = await other.made(
        "marketer",
        "POST",
        "/campaigns",
        {"name": "Theirs", "campaign_type": "other", "start_date": "2027-01-01"},
    )
    assert problem(await t.plan(campaign_id=theirs["id"])) == (422, "campaign_not_found")

    for path in (
        "/calendar-entries?from=2027-01-01&to=2027-01-31",
        f"/calendar-entries/{entry['id']}",
    ):
        r = await t.client.get(f"{t.base}{path}", headers=auth(other.subs["owner"]))
        assert r.status_code in (403, 404)
    for method, path, body in (
        ("GET", f"/calendar-entries/{entry['id']}", None),
        ("GET", f"/calendar-entries/{entry['id']}/revisions", None),
        (
            "PATCH",
            f"/calendar-entries/{entry['id']}",
            {"version": 1, "topic": "x", "reason": "Mine"},
        ),
        ("POST", f"/calendar-entries/{entry['id']}/status", {"version": 1, "status": "idea"}),
    ):
        assert (await other.call("owner", method, path, body)).status_code == 404

    second = await t.client.post(
        f"/api/v1/orgs/{t.org}/brands", json={"name": "Second"}, headers=auth(t.subs["owner"])
    )
    other_brand = f"/api/v1/orgs/{t.org}/brands/{second.json()['id']}"
    listed = await t.client.get(
        f"{other_brand}/calendar-entries?from=2027-01-01&to=2027-01-31",
        headers=auth(t.subs["owner"]),
    )
    assert listed.json() == []
    single = await t.client.get(
        f"{other_brand}/calendar-entries/{entry['id']}", headers=auth(t.subs["owner"])
    )
    assert single.status_code == 404

    assert (await t.call("viewer", "GET", f"/calendar-entries/{entry['id']}")).status_code == 200
    viewer = await t.call(
        "viewer",
        "POST",
        "/calendar-entries",
        {
            "topic": "x",
            "objective_id": t.objective,
            "kpi_key": "roas",
            "channel": "instagram",
            "format": "post",
            "planned_local": "2027-01-06T10:00:00",
        },
    )
    assert viewer.status_code == 403
    viewer_move = await t.call(
        "viewer",
        "POST",
        f"/calendar-entries/{entry['id']}/status",
        {"version": 1, "status": "idea"},
    )
    assert viewer_move.status_code == 403
