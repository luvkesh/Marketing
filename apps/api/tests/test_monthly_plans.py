"""Monthly plans (backlog 3.4.3): people ask for a month, the planner's items are checked in
code, the gateway decides ``calendar.plan_month``, and people approve or reject what waits."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select

from mos.agents import registry
from mos.agents.contracts import BrandReview, MonthlyPlan, MonthlyPlanRequest, PlannedItem
from mos.agents.definition import AgentDefinition
from mos.agents.models import AgentExecution
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.iam.permissions import permissions_for
from mos.integrations.models import IntegrationAccount
from mos.outbox.models import OutboxEvent
from mos.planning import calendar
from mos.planning import monthly as svc
from mos.planning.models import MonthlyPlan as PlanRow
from mos.workflow import service as workflow
from tests import helpers
from tests.conftest import DbHandles
from tests.helpers import make_client, user_id_of
from tests.test_calendar import Team, approved_strategy, problem, team

pytestmark = pytest.mark.integration

# Two months ahead, so the test never plans in the past whenever it runs.
MONTH = svc.first_of(date.today() + timedelta(days=62))
NEXT = svc.first_of(MONTH + timedelta(days=40))
PASS = BrandReview(verdict="pass", issues=[], confidence="high")
REVISE = BrandReview.model_validate(
    {
        "verdict": "revise",
        "issues": [
            {
                "severity": "major",
                "rule": "No price promises",
                "excerpt": "cheapest fares",
                "suggestion": "Say 'great fares'",
            }
        ],
        "confidence": "high",
    }
)


def planners(*, active: bool = True, delegated: bool = True) -> registry.Registry:
    source = registry.DEFINITIONS_DIR / "executive_strategy" / "cmo.monthly_planner.v1.yaml"
    base = yaml.safe_load(source.read_text())
    definition = AgentDefinition.model_validate(
        {
            **base,
            "status": "active" if active else "draft",
            "actions_requested": ["calendar.plan_month"] if delegated else [],
        }
    )
    return registry.Registry([definition])


ACTIVE = planners()


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


def day(n: int, month: date = MONTH) -> str:
    return (month + timedelta(days=n - 1)).isoformat()


class Desk:
    """A team, the system that runs the workflow, and the planner's runs."""

    def __init__(self, t: Team, test_db: DbHandles, owner_id: UUID) -> None:
        self.t, self.test_db = t, test_db
        self.org, self.brand = UUID(t.org), UUID(t.brand)
        self.system = OrgContext(org_id=self.org, actor_type="system", actor_id=None)
        self.owner = OrgContext(
            org_id=self.org,
            actor_type="user",
            actor_id=owner_id,
            user_id=owner_id,
            role="owner",
            permissions=permissions_for("owner"),
        )

    def item(self, key: str, n: int, **fields: Any) -> PlannedItem:
        return PlannedItem.model_validate(
            {
                "key": key,
                "topic": f"Topic {key}",
                "brief": "A short brief.",
                "objective_id": self.t.objective,
                "kpi_key": "engaged_sessions",
                "channel": "instagram",
                "format": "carousel",
                "day": day(n),
                "time": "10:00",
                "rationale": "Serves the revenue objective.",
                **fields,
            }
        )

    async def ask(self, month: date = MONTH, **body: Any) -> dict[str, Any]:
        r = await self.t.call(
            "marketer", "POST", "/monthly-plans", {"month": day(10, month), **body}
        )
        assert r.status_code == 202, r.text
        out: dict[str, Any] = r.json()
        return out

    async def run(self) -> UUID:
        async with tenant_session(self.system, self.test_db.app_maker) as session:
            run = AgentExecution(
                organization_id=self.org,
                brand_id=self.brand,
                agent_id=svc.PLANNER,
                agent_version=1,
                definition_hash="0" * 64,
                runtime_template="llm_structured",
                runtime_version=1,
                input_contract="cmo.monthly_plan_request@1",
                output_contract="cmo.monthly_plan@1",
                input_hash="1" * 64,
                status="succeeded",
                output={"ok": True},
                tool_calls=[],
                cost_nanos=0,
                cost_limit_nanos=2_000_000_000,
                currency="USD",
                over_limit=False,
                latency_ms=10,
                requested_by_type="workflow",
            )
            session.add(run)
            await session.flush()
            return run.id

    async def draft(self, plan_id: str, *items: PlannedItem) -> tuple[PlanRow, UUID]:
        """What the workflow does with one planner attempt."""
        run_id = await self.run()
        async with tenant_session(self.system, self.test_db.app_maker) as session:
            row = await session.get(PlanRow, UUID(plan_id))
            assert row is not None
            if row.status == "requested":
                instance = await workflow.create_instance(
                    session,
                    self.system,
                    brand_id=self.brand,
                    definition_key="monthly_plan",
                    definition_version=1,
                    trigger_type="event",
                )
                await svc.start_drafting(session, self.system, row.id, instance.id)
            output = MonthlyPlan(summary="A month of monsoon travel ideas.", items=list(items))
            plan = await svc.record_draft(session, self.system, row.id, run_id, output)
        return plan, run_id

    async def decide(
        self,
        plan_id: str,
        run_id: UUID,
        review: BrandReview | None = PASS,
        agents: registry.Registry = ACTIVE,
    ) -> PlanRow:
        agent = OrgContext(org_id=self.org, actor_type="agent", actor_id=run_id)
        async with tenant_session(agent, self.test_db.app_maker) as session:
            return await svc.decide(session, agent, UUID(plan_id), review, agents=agents)

    async def escalate(self, plan_id: str) -> PlanRow:
        async with tenant_session(self.system, self.test_db.app_maker) as session:
            return await svc.escalate(session, self.system, UUID(plan_id))

    async def level(self, level: int) -> None:
        async with tenant_session(self.owner, self.test_db.app_maker) as session:
            await helpers.set_level(session, self.owner, level, department="executive_strategy")

    async def shown(self, plan_id: str) -> dict[str, Any]:
        return await self.t.made("viewer", "GET", f"/monthly-plans/{plan_id}", None)

    async def rows(self, path: str, who: str = "viewer") -> list[dict[str, Any]]:
        r = await self.t.call(who, "GET", path)
        assert r.status_code == 200, r.text
        out: list[dict[str, Any]] = r.json()
        return out

    async def entries(self, month: date = MONTH) -> list[dict[str, Any]]:
        last = svc.last_of(month).isoformat()
        return await self.rows(f"/calendar-entries?from={month.isoformat()}&to={last}")


async def desk(client: AsyncClient, test_db: DbHandles) -> Desk:
    t = await team(client, test_db)
    return Desk(t, test_db, await user_id_of(client, t.subs["owner"]))


async def test_people_ask_for_a_month_and_approve_what_waits(
    client: AsyncClient, test_db: DbHandles
) -> None:
    d = await desk(client, test_db)
    body = {"month": day(10), "entries_wanted": 3, "constraints": ["No posts on Sundays"]}
    for who in ("viewer", "approver"):
        assert (await d.t.call(who, "POST", "/monthly-plans", body)).status_code == 403
    asked = await d.ask(entries_wanted=3, constraints=["No posts on Sundays"])
    assert (asked["month"], asked["status"], asked["constraints"]) == (
        MONTH.isoformat(),
        "requested",
        ["No posts on Sundays"],
    )
    assert (asked["items"], asked["decision"], asked["attempts"]) == ([], None, 0)
    again = await d.t.call("marketer", "POST", "/monthly-plans", body)
    assert problem(again) == (409, "plan_in_progress")
    gone = await d.t.call("marketer", "POST", "/monthly-plans", {"month": "2020-01-01"})
    assert problem(gone) == (422, "month_passed")
    far = await d.t.call("marketer", "POST", "/monthly-plans", {"month": "9999-12-01"})
    assert problem(far) == (422, "month_too_far")
    async with tenant_session(d.system, test_db.app_maker) as session:
        events = await session.scalars(
            select(OutboxEvent).where(OutboxEvent.entity_id == UUID(asked["id"]))
        )
        assert [e.event_type for e in events] == [svc.REQUESTED]

    # First attempt: two items break the calendar's rules; the planner hears why.
    plan, _ = await d.draft(
        asked["id"],
        d.item("guide", 5),
        d.item("wrong-format", 6, format="newsletter"),
        d.item("next-month", 3, day=day(3, NEXT)),
    )
    assert [bool(i["issues"]) for i in plan.items] == [False, True, True]
    outside = svc.day_label(date.fromisoformat(day(3, NEXT)))
    assert svc.feedback(plan.items) == [
        "Item 'wrong-format': instagram takes post, carousel, reel, story",
        f"Item 'next-month': {outside} is not in {svc.month_label(MONTH)}.",
    ]
    async with tenant_session(d.system, test_db.app_maker) as session:
        request = await svc.planner_input(session, plan, svc.feedback(plan.items))
    assert request.feedback == svc.feedback(plan.items)
    assert request.constraints == ["No posts on Sundays"]

    # Second attempt passes; at L1 the gateway keeps it for a person.
    plan, run_id = await d.draft(
        asked["id"],
        d.item("guide", 5),
        d.item("reel", 6, channel="instagram", format="reel", time="18:30"),
        d.item("video", 12, channel="youtube", format="video"),
    )
    assert (plan.attempts, svc.valid(plan.items) == plan.items) == (2, True)
    decided = await d.decide(asked["id"], run_id)
    assert decided.status == "proposed"
    shown = await d.shown(asked["id"])
    assert (shown["decision"], shown["autonomy_level"]) == ("deny", 1)
    assert shown["reasons"][-1]["code"] == "advisory_only"
    assert shown["review"] == {"verdict": "pass", "issues": []}
    assert shown["planner_execution_id"] == str(run_id)
    assert [i["key"] for i in shown["items"]] == ["guide", "reel", "video"]
    assert (shown["items"][1]["time"], shown["items"][1]["entry_id"]) == ("18:30", None)
    assert await d.entries() == []
    (listed,) = await d.rows("/monthly-plans?status=proposed")
    assert listed["id"] == asked["id"]

    # A person who can edit the calendar approves: the entries are theirs and name the plan.
    path = f"/monthly-plans/{asked['id']}/approve"
    assert (await d.t.call("approver", "POST", path, {})).status_code == 403
    approved = await d.t.made("marketer", "POST", path, {"note": "Looks right"})
    assert (approved["status"], approved["note"]) == ("applied", "Looks right")
    marketer = await user_id_of(client, d.t.subs["marketer"])
    assert approved["decided_by"] == str(marketer)
    made = await d.entries()
    assert sorted(e["topic"] for e in made) == ["Topic guide", "Topic reel", "Topic video"]
    assert {(e["created_by_type"], e["created_by_id"], e["status"]) for e in made} == {
        ("user", str(marketer), "planned")
    }
    assert {i["entry_id"] for i in approved["items"]} == {e["id"] for e in made}
    reel = next(e for e in made if e["topic"] == "Topic reel")
    assert reel["planned_local"] == f"{day(6)}T18:30:00"
    history = await d.rows(f"/calendar-entries/{reel['id']}/revisions")
    assert history[0]["reason"] == f"From the monthly plan for {svc.month_label(MONTH)}"
    async with tenant_session(d.system, test_db.app_maker) as session:
        assert {e.id for e in await svc.entries_of(session, UUID(asked["id"]))} == {
            UUID(e["id"]) for e in made
        }
    assert problem(await d.t.call("marketer", "POST", path, {})) == (409, "plan_applied")

    # A new plan for the same month can be asked for once the last one is closed.
    assert (await d.ask(entries_wanted=2))["status"] == "requested"


async def test_at_l5_a_reviewed_plan_goes_on_the_calendar_as_the_planner(
    client: AsyncClient, test_db: DbHandles
) -> None:
    d = await desk(client, test_db)
    await d.level(5)
    asked = await d.ask(entries_wanted=2)
    _, run_id = await d.draft(asked["id"], d.item("guide", 5), d.item("tips", 8))
    decided = await d.decide(asked["id"], run_id)
    assert decided.status == "applied"
    made = await d.entries()
    assert {(e["created_by_type"], e["created_by_id"]) for e in made} == {("agent", str(run_id))}
    history = await d.rows(f"/calendar-entries/{made[0]['id']}/revisions")
    assert (history[0]["actor_type"], history[0]["agent_execution_id"]) == ("agent", str(run_id))
    shown = await d.shown(asked["id"])
    assert (shown["decision"], shown["decided_by"]) == ("allow", None)

    # The Brand Guardian asks for changes: the plan waits for a person even at L5.
    asked = await d.ask(NEXT, entries_wanted=1)
    _, run_id = await d.draft(asked["id"], d.item("guide", 5, day=day(5, NEXT)))
    revised = await d.decide(asked["id"], run_id, REVISE)
    assert (revised.status, revised.reason) == (
        "proposed",
        "The Brand Guardian asked for changes: No price promises",
    )
    assert await d.entries(NEXT) == []
    rejected = await d.t.made(
        "marketer", "POST", f"/monthly-plans/{asked['id']}/reject", {"note": "Not now"}
    )
    assert (rejected["status"], rejected["note"]) == ("rejected", "Not now")
    assert await d.entries(NEXT) == []


async def test_plans_that_break_the_rules_or_lack_delegation_never_reach_the_calendar(
    client: AsyncClient, test_db: DbHandles
) -> None:
    d = await desk(client, test_db)
    await d.level(5)

    # Still invalid after the retry: escalated; a person may approve the valid items only.
    asked = await d.ask(entries_wanted=2)
    await d.draft(asked["id"], d.item("guide", 5), d.item("bad", 6, kpi_key="nope"))
    _, run_id = await d.draft(asked["id"], d.item("guide", 5), d.item("bad", 6, kpi_key="nope"))
    with pytest.raises(ProblemError) as raised:
        await d.decide(asked["id"], run_id)
    assert raised.value.code == "plan_has_issues"
    with pytest.raises(ProblemError) as raised:
        await d.draft(asked["id"], d.item("guide", 5))
    assert raised.value.code == "attempts_used"
    escalated = await d.escalate(asked["id"])
    assert (escalated.status, escalated.reason) == (
        "escalated",
        "1 of 2 items still breaks the calendar's rules after a retry.",
    )
    approved = await d.t.made("marketer", "POST", f"/monthly-plans/{asked['id']}/approve", {})
    assert [bool(i["entry_id"]) for i in approved["items"]] == [True, False]
    assert approved["items"][1]["issues"] == [
        {"code": "unknown_kpi", "message": "KPIs must be in the registry"}
    ]
    assert len(await d.entries()) == 1

    # Nothing valid: a person cannot approve it.
    asked = await d.ask(NEXT, entries_wanted=1)
    await d.draft(asked["id"], d.item("late", 2, day=day(2, MONTH)))
    await d.draft(asked["id"], d.item("late", 2, day=day(2, MONTH)))
    await d.escalate(asked["id"])
    path = f"/monthly-plans/{asked['id']}/approve"
    assert problem(await d.t.call("marketer", "POST", path, {})) == (422, "nothing_to_apply")
    assert (await d.shown(asked["id"]))["status"] == "escalated"

    # A planner without the delegation is refused, with the gateway's reasons.
    asked = await d.ask(NEXT + timedelta(days=40), entries_wanted=1)
    target = svc.first_of(NEXT + timedelta(days=40))
    _, run_id = await d.draft(asked["id"], d.item("guide", 5, day=day(5, target)))
    refused = await d.decide(asked["id"], run_id, agents=planners(delegated=False))
    assert refused.status == "refused"
    shown = await d.shown(asked["id"])
    assert shown["decision"] == "deny"
    assert refused.reason == "; ".join(r["message"] for r in shown["reasons"])
    path = f"/monthly-plans/{asked['id']}/approve"
    assert problem(await d.t.call("marketer", "POST", path, {})) == (409, "plan_refused")

    # Only the run that drafted the plan submits it, and only an agent does.
    asked = await d.ask(target, entries_wanted=1)
    _, run_id = await d.draft(asked["id"], d.item("guide", 6, day=day(6, target)))
    with pytest.raises(ProblemError) as raised:
        await d.decide(asked["id"], uuid4())
    assert raised.value.code == "not_the_planner"


async def test_the_planner_sees_the_brand_s_plan_inputs(
    client: AsyncClient, test_db: DbHandles
) -> None:
    d = await desk(client, test_db)
    await approved_strategy(d.t, MONTH.isoformat(), svc.last_of(MONTH).isoformat())
    campaign = await d.t.made(
        "marketer",
        "POST",
        "/campaigns",
        {
            "name": "Monsoon",
            "campaign_type": "seasonal",
            "start_date": MONTH.isoformat(),
            "end_date": day(20),
        },
    )
    await d.t.plan(topic="Already there", planned_local=f"{day(4)}T09:00:00")
    asked = await d.ask(entries_wanted=12, constraints=["Hindi and English only"])
    async with tenant_session(d.system, test_db.app_maker) as session:
        plan = await session.get(PlanRow, UUID(asked["id"]))
        assert plan is not None
        request = await svc.planner_input(session, plan)
    assert (request.month, request.entries_wanted, request.timezone) == (
        MONTH,
        12,
        "Asia/Kolkata",
    )
    assert [(str(o.id), o.name) for o in request.objectives] == [(d.t.objective, "Revenue")]
    assert [p.key for p in request.pillars] == ["destinations", "travel_tips"]
    assert [(str(c.id), c.name) for c in request.campaigns] == [(campaign["id"], "Monsoon")]
    assert request.already_planned == ["Already there"]
    assert request.constraints == ["Hindi and English only"]
    assert "engaged_sessions" in {k.key for k in request.kpis}
    assert {c.channel: c.formats for c in request.channels}["youtube"] == [
        "video",
        "short",
        "live",
    ]


async def test_the_planner_gets_connected_channels_first_within_its_limit(
    client: AsyncClient, test_db: DbHandles
) -> None:
    # There are more calendar channels than the planner takes.
    limit = MonthlyPlanRequest.model_fields["channels"].metadata
    assert any(getattr(m, "max_length", None) == svc.MAX_PLAN_CHANNELS for m in limit)
    assert len(calendar.CHANNEL_FORMATS) > svc.MAX_PLAN_CHANNELS
    last = list(calendar.CHANNEL_FORMATS)[-1]
    d = await desk(client, test_db)
    await approved_strategy(d.t, MONTH.isoformat(), svc.last_of(MONTH).isoformat())
    asked = await d.ask(entries_wanted=3)
    async with tenant_session(d.system, test_db.app_maker) as session:
        plan = await session.get(PlanRow, UUID(asked["id"]))
        assert plan is not None
        before = [c.channel for c in (await svc.planner_input(session, plan)).channels]
        assert before == list(calendar.CHANNEL_FORMATS)[: svc.MAX_PLAN_CHANNELS]
        assert last not in before
        session.add(
            IntegrationAccount(
                organization_id=d.org,
                brand_id=d.brand,
                platform=last,
                channel=last,
                account_ref="acct",
                display_name="Connected",
                data_realm=plan.data_realm,
                status="connected",
                connected_by=uuid4(),
                connected_at=datetime.now(UTC),
                connect_action_id=uuid4(),
            )
        )
        await session.flush()
        after = [c.channel for c in (await svc.planner_input(session, plan)).channels]
    assert after[0] == last
    assert len(after) == svc.MAX_PLAN_CHANNELS


async def test_plans_stay_inside_their_organization(
    client: AsyncClient, test_db: DbHandles
) -> None:
    d = await desk(client, test_db)
    other = await desk(client, test_db)
    asked = await d.ask(entries_wanted=1)
    assert (await other.t.call("owner", "GET", f"/monthly-plans/{asked['id']}")).status_code == 404
    assert await other.rows("/monthly-plans", "owner") == []
    async with tenant_session(other.system, test_db.app_maker) as session:
        assert await session.get(PlanRow, UUID(asked["id"])) is None
    # A person of another organization cannot reach this brand at all.
    foreign = await client.get(
        f"{d.t.base}/monthly-plans", headers=helpers.auth(other.t.subs["owner"])
    )
    assert foreign.status_code in (403, 404)
    # The plan is never decided outside a planner run.
    async with tenant_session(d.owner, test_db.app_maker) as session:
        with pytest.raises(ProblemError) as raised:
            await svc.decide(session, d.owner, UUID(asked["id"]), PASS)
    assert raised.value.code == "agent_required"
