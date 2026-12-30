"""A month planned in one go (backlog 3.4.4): a person picks a goal and a month; the ideas,
a strategy and the calendar are drafted under their own rules; nothing is used until the
person approves, and one approval then does it all."""

import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select

from mos.agents import registry
from mos.agents.definition import AgentDefinition
from mos.audit.models import AuditEvent
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route, ToolCall, Usage
from mos.orchestration import agent_tasks, month_kit, monthly_plan, opportunity_suggestion
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.types import (
    MonthKitRunRequest,
    MonthKitStep,
    MonthlyPlanRunRequest,
    OpportunitySuggestionRunRequest,
)
from mos.outbox.models import OutboxEvent
from mos.planning import month_kits as svc
from mos.planning import monthly
from mos.planning.models import MonthKit
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, new_org, new_sub, user_id_of
from tests.test_calendar import approved_strategy, problem
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done
from tests.test_monthly_plans import MONTH, NEXT, Desk, day, desk

pytestmark = pytest.mark.integration

INPUT = re.compile(r'<input contract="([a-z_.]+@1)">\n(.*)\n</input>', re.S)
LAST = monthly.last_of(MONTH)


class Team:
    """Every agent of a month kit, scripted: the analyst proposes one idea per finding, the
    strategist two pillars, the planner one entry per pillar it was given (or two entries
    without pillars), and the Brand Guardian passes."""

    name = "scripted"

    def __init__(self, *, pillars: tuple[str, ...] = ("trips", "tips"), plan: bool = True) -> None:
        self.pillars, self.plan = pillars, plan
        self.seen: list[str] = []
        self.inputs: dict[str, dict[str, Any]] = {}

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        title = str((request.output_schema or {}).get("title"))
        match = INPUT.search(request.messages[0].text)
        given: dict[str, Any] = json.loads(match[2]) if match else {}
        if title == "OpportunityCandidates" and len(request.messages) == 1:
            call = ToolCall("t0", "research_findings_read", {})
            return Completion("", "tool_use", Usage(1_000, 50), "m", tool_calls=(call,))
        self.seen.append(title)
        self.inputs[title] = given
        return done(json.dumps(getattr(self, f"_{title}")(given)))

    def _OpportunityCandidates(self, given: dict[str, Any]) -> dict[str, Any]:  # noqa: N802
        return {
            "summary": "Ideas from the findings.",
            "candidates": [
                {
                    "topic": f"Guide to {f['topic']}",
                    "description": f"Content on {f['topic'].lower()}.",
                    "risks": [],
                    "finding_ids": [f["finding_id"]],
                    "objective_ids": [o["objective_id"] for o in given["objectives"][:1]],
                    "segment_ids": [],
                }
                for f in given["findings"][:2]
            ],
            "gaps": [],
            "confidence": "medium",
        }

    def _StrategyDraft(self, given: dict[str, Any]) -> dict[str, Any]:  # noqa: N802
        share = 100 // len(self.pillars)
        shares = [share] * (len(self.pillars) - 1)
        shares.append(100 - sum(shares))
        return {
            "title": f"Strategy from {given['period_start']}",
            "summary": "Speak to families planning short trips, and make booking easy.",
            "pillars": [
                {"key": k, "name": k.title(), "description": "What goes here.", "mix_target_pct": s}
                for k, s in zip(self.pillars, shares, strict=True)
            ],
            "objective_ids": [given["goal_id"] or given["objectives"][0]["id"]],
            "confidence": "medium",
        }

    def _MonthlyPlan(self, given: dict[str, Any]) -> dict[str, Any]:  # noqa: N802
        if not self.plan:
            return {"summary": "Nothing usable.", "items": [self._item(given, "bad", 4, "tiktok")]}
        keys = [p["key"] for p in given["pillars"]] or [None, None]
        items = [
            self._item(given, f"entry-{n}", 5 + n, "instagram", pillar_key=key)
            for n, key in enumerate(keys)
        ]
        return {"summary": "A month of travel ideas.", "items": items}

    @staticmethod
    def _item(given: dict[str, Any], key: str, n: int, channel: str, **more: Any) -> dict[str, Any]:
        return {
            "key": key,
            "topic": f"Topic {key}",
            "brief": "A short brief.",
            "objective_id": given["objectives"][0]["id"],
            "kpi_key": "engaged_sessions",
            "channel": channel,
            "format": "carousel",
            "day": day(n),
            "time": "10:00",
            "rationale": "Serves the goal.",
            **more,
        }

    def _BrandReview(self, given: dict[str, Any]) -> dict[str, Any]:  # noqa: N802
        return {"verdict": "pass", "issues": [], "confidence": "high"}


def strategists(*, active: bool = True) -> list[AgentDefinition]:
    source = registry.DEFINITIONS_DIR / "executive_strategy" / "cmo.strategist.v1.yaml"
    base = yaml.safe_load(source.read_text())
    return [AgentDefinition.model_validate({**base, "status": "active" if active else "draft"})]


def use_strategist(monkeypatch: pytest.MonkeyPatch, *, active: bool) -> None:
    """The real definitions, with the strategist active or a draft."""
    real = [d for d in registry.registry().versions() if d.id != svc.STRATEGIST]
    agents = registry.Registry(real + strategists(active=active))
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)


@pytest.fixture
def active_strategist(monkeypatch: pytest.MonkeyPatch) -> None:
    use_strategist(monkeypatch, active=True)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def finding(d: Desk, topic: str) -> str:
    retrieved = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    source = await d.t.made(
        "owner",
        "POST",
        "/research/sources",
        {
            "kind": "reference",
            "title": f"{topic} report",
            "publisher": "Example Research",
            "retrieved_at": retrieved,
        },
    )
    made = await d.t.made(
        "owner",
        "POST",
        "/research/findings",
        {
            "topic": topic,
            "summary": f"Bookings for {topic.lower()} rose.",
            "relevance": "0.8",
            "evidence_grade": "C",
            "sources": [{"source_id": source["id"]}],
        },
    )
    return str(made["id"])


async def ask(d: Desk, who: str = "marketer", **body: Any) -> dict[str, Any]:
    sent = {"month": day(10), "objective_id": d.t.objective, "entries_wanted": 4, **body}
    r = await d.t.call(who, "POST", "/month-kits", sent)
    assert r.status_code == 202, r.text
    out: dict[str, Any] = r.json()
    return out


async def shown(d: Desk, kit_id: str, who: str = "viewer") -> dict[str, Any]:
    return await d.t.made(who, "GET", f"/month-kits/{kit_id}", None)


def services(provider: Team) -> AgentServices:
    gateway = Gateway({"anthropic": provider, "backup": provider}, ROUTES, BACKUP_PRICES)
    return AgentServices(gateway, LocalHashingEmbedder())


async def _agent(test_db: DbHandles, d: Desk, task_id: UUID, provider: Team) -> None:
    async with tenant_session(d.system, test_db.app_maker) as session:
        assert await agent_tasks.claim(session, d.system, task_id) == "in_progress"
    async with tenant_session(d.system, test_db.app_maker) as session:
        await agent_tasks.run(session, d.system, services(provider), task_id, final_attempt=True)


async def run_kit(test_db: DbHandles, d: Desk, kit_id: str, provider: Team) -> MonthKitStep:
    """What the MonthKit workflow does, with its child workflows, step by step in one
    process."""
    ctx, maker = d.system, test_db.app_maker
    request = MonthKitRunRequest(org_id=d.org, kit_id=UUID(kit_id))
    async with tenant_session(ctx, maker) as session:
        step = await month_kit.prepare(session, ctx, request, f"test/{uuid7()}")
    if step.status != "working":
        return step
    if step.suggestion_id is not None:
        ideas = OpportunitySuggestionRunRequest(org_id=d.org, suggestion_id=step.suggestion_id)
        async with tenant_session(ctx, maker) as session:
            asked = await opportunity_suggestion.prepare(session, ctx, ideas, f"test/{uuid7()}")
        if asked.task_id is not None:
            await _agent(test_db, d, asked.task_id, provider)
            async with tenant_session(ctx, maker) as session:
                await opportunity_suggestion.record(session, ctx, ideas, asked.task_id)
    async with tenant_session(ctx, maker) as session:
        step = await month_kit.strategy(session, ctx, request)
    if step.task_id is not None:
        await _agent(test_db, d, step.task_id, provider)
    async with tenant_session(ctx, maker) as session:
        step = await month_kit.calendar(session, ctx, request, step.task_id)
    if step.plan_id is not None:
        plan = MonthlyPlanRunRequest(org_id=d.org, plan_id=step.plan_id)
        async with tenant_session(ctx, maker) as session:
            at = await monthly_plan.prepare(session, ctx, plan, f"test/{uuid7()}")
        for _ in range(5):
            if at.next == "done" or at.task_id is None:
                break
            await _agent(test_db, d, at.task_id, provider)
            async with tenant_session(ctx, maker) as session:
                if at.next == "draft":
                    at = await monthly_plan.check(session, ctx, plan, at.task_id)
                else:
                    at = await monthly_plan.decide(session, ctx, plan, at.task_id)
    async with tenant_session(ctx, maker) as session:
        return await month_kit.finish(session, ctx, request)


async def audited(test_db: DbHandles, d: Desk, kit_id: str) -> list[str]:
    async with tenant_session(d.system, test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.entity_id == UUID(kit_id))
            .order_by(AuditEvent.seq)
        )
        return list(rows)


@pytest.mark.usefixtures("active_strategist")
async def test_one_approval_accepts_the_ideas_approves_the_strategy_and_fills_the_calendar(
    client: AsyncClient, test_db: DbHandles
) -> None:
    d = await desk(client, test_db)
    await d.level(5)  # even on autopilot, a month kit's plan waits for the person
    await finding(d, "Monsoon treks")
    body = {"month": day(10), "objective_id": d.t.objective}
    for who in ("viewer", "approver"):
        assert (await d.t.call(who, "POST", "/month-kits", body)).status_code == 403
    stranger = {**body, "objective_id": str(uuid4())}
    assert problem(await d.t.call("marketer", "POST", "/month-kits", stranger)) == (
        422,
        "objective_not_found",
    )
    past = {**body, "month": "2020-01-01"}
    assert problem(await d.t.call("marketer", "POST", "/month-kits", past)) == (422, "month_passed")
    # A month after the goal ends (31 Dec 2027) is refused, with the goal's dates.
    after = await d.t.call("marketer", "POST", "/month-kits", {**body, "month": "2028-02-01"})
    assert problem(after) == (422, "month_outside_goal")
    assert "31 Dec 2027" in after.json()["title"]

    asked = await ask(d)
    assert (asked["month"], asked["status"], asked["objective_name"]) == (
        MONTH.isoformat(),
        "requested",
        "Revenue",
    )
    assert {k: v["status"] for k, v in asked["steps"].items()} == {
        "ideas": "waiting",
        "strategy": "waiting",
        "calendar": "waiting",
    }
    assert (asked["plan"]["status"], asked["ideas"]["status"]) == ("requested", "requested")
    assert problem(await d.t.call("marketer", "POST", "/month-kits", body)) == (
        409,
        "kit_in_progress",
    )
    # The kit's own workflow runs its parts: only the kit's event goes out.
    async with tenant_session(d.system, test_db.app_maker) as session:
        events = await session.scalars(
            select(OutboxEvent.event_type).where(
                OutboxEvent.entity_id.in_(
                    [
                        UUID(asked["id"]),
                        UUID(asked["plan"]["id"]),
                        UUID(asked["ideas"]["suggestion_id"]),
                    ]
                )
            )
        )
        assert list(events) == [svc.REQUESTED]

    provider = Team()
    step = await run_kit(test_db, d, asked["id"], provider)
    assert step.status == "ready"
    assert provider.seen == ["OpportunityCandidates", "StrategyDraft", "MonthlyPlan", "BrandReview"]
    # The strategist saw the goal and the idea; the planner the goal, the idea and the pillars.
    drafted = provider.inputs["StrategyDraft"]
    assert (drafted["goal_id"], drafted["period_start"], drafted["period_end"]) == (
        d.t.objective,
        MONTH.isoformat(),
        LAST.isoformat(),
    )
    assert drafted["idea_topics"] == ["Guide to Monsoon treks"]
    planned = provider.inputs["MonthlyPlan"]
    assert planned["constraints"] == [
        "Lead with this goal: Revenue",
        "Build on this idea if it fits: Guide to Monsoon treks",
    ]
    assert [p["key"] for p in planned["pillars"]] == ["trips", "tips"]

    kit = await shown(d, asked["id"])
    assert kit["steps"] == {
        "ideas": {"status": "done", "note": "1 idea to approve"},
        "strategy": {"status": "done", "note": "2 themes to approve"},
        "calendar": {"status": "done", "note": "2 calendar entries to approve"},
    }
    assert kit["needs_strategy_approval"] is True
    assert [(i["topic"], i["status"], i["included"]) for i in kit["ideas"]["ideas"]] == [
        ("Guide to Monsoon treks", "pending", True)
    ]
    assert (kit["strategy"]["status"], kit["strategy"]["version"]) == ("in_review", 1)
    assert [p["mix_target_pct"] for p in kit["strategy"]["pillars"]] == [50, 50]
    assert (kit["plan"]["status"], kit["plan"]["reason"]) == ("proposed", monthly.KIT_WAITS)
    assert [(i["pillar_key"], i["issues"]) for i in kit["plan"]["items"]] == [
        ("trips", []),
        ("tips", []),
    ]
    # Nothing is in use yet.
    assert await d.entries() == []
    assert await d.rows("/opportunities") == []
    assert await d.rows(f"/strategies/current?on={day(3)}") == []

    # The plan is decided with its kit, and approving the strategy needs that permission.
    alone = await d.t.call("marketer", "POST", f"/monthly-plans/{kit['plan']['id']}/approve", {})
    assert problem(alone) == (409, "part_of_month_kit")
    path = f"/month-kits/{asked['id']}/approve"
    assert problem(await d.t.call("marketer", "POST", path, {})) == (403, "forbidden")
    assert (await d.t.call("viewer", "POST", path, {})).status_code == 403

    approved = await d.t.made("owner", "POST", path, {"note": "Go"})
    owner = await user_id_of(client, d.t.subs["owner"])
    assert (approved["status"], approved["note"], approved["decided_by"]) == (
        "applied",
        "Go",
        str(owner),
    )
    assert approved["outcome"] == {
        "ideas_accepted": 1,
        "strategy_approved": True,
        "entries_created": 2,
    }
    # Once approved, each step says what the approval did (bug sweep: it still said "to approve").
    assert approved["steps"] == {
        "ideas": {"status": "done", "note": "1 idea accepted"},
        "strategy": {"status": "done", "note": "Approved"},
        "calendar": {"status": "done", "note": "2 posts added to the calendar"},
    }
    made = await d.entries()
    assert sorted((e["topic"], e["pillar_key"]) for e in made) == [
        ("Topic entry-0", "trips"),
        ("Topic entry-1", "tips"),
    ]
    assert {(e["created_by_type"], e["created_by_id"], e["strategy_id"]) for e in made} == {
        ("user", str(owner), approved["strategy"]["id"])
    }
    (strategy,) = await d.rows(f"/strategies/current?on={day(3)}")
    assert (strategy["status"], strategy["created_by_type"], strategy["approved_by_id"]) == (
        "approved",
        "agent",
        str(owner),
    )
    # Its posts are started at once, written ahead, as the person who asked for the month
    # (one-click month, part 4), so someone else approves them in the month review.
    assert approved["posts_started"] == 2
    posts = await d.rows("/auto-posts")
    assert sorted(p["calendar_entry_id"] for p in posts) == sorted(e["id"] for e in made)
    assert {(p["ahead"], p["started_by"]) for p in posts} == {(True, asked["requested_by"])}
    (idea,) = await d.rows("/opportunities")
    assert (idea["topic"], idea["status"]) == ("Guide to Monsoon treks", "accepted")
    assert idea["proposed_by_execution_id"] is not None
    assert problem(await d.t.call("owner", "POST", path, {})) == (409, "kit_applied")
    assert await audited(test_db, d, asked["id"]) == [
        "month_kit.requested",
        "month_kit.working",
        "month_kit.ready",
        "month_kit.approved",
    ]
    (listed,) = await d.rows(f"/month-kits?month={day(3)}")
    assert listed["id"] == asked["id"]
    assert await d.rows(f"/month-kits?month={day(3, NEXT)}") == []


async def test_steps_that_cannot_run_are_skipped_with_the_reason_and_a_kit_can_be_rejected(
    client: AsyncClient, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No research: no ideas. No active strategist: no strategy. The calendar is still
    drafted, without pillars, and rejecting the kit keeps it off the calendar."""
    use_strategist(monkeypatch, active=False)
    d = await desk(client, test_db)
    asked = await ask(d)
    assert asked["ideas"] is None
    assert asked["steps"]["ideas"] == {"status": "skipped", "note": svc.NO_FINDINGS}

    provider = Team()
    step = await run_kit(test_db, d, asked["id"], provider)
    assert step.status == "ready"
    assert provider.seen == ["MonthlyPlan", "BrandReview"]
    kit = await shown(d, asked["id"])
    assert kit["steps"]["strategy"] == {"status": "skipped", "note": svc.NO_STRATEGIST}
    assert (kit["strategy"], kit["needs_strategy_approval"]) == (None, False)
    assert [i["pillar_key"] for i in kit["plan"]["items"]] == [None, None]

    path = f"/month-kits/{asked['id']}/reject"
    assert (await d.t.call("viewer", "POST", path, {})).status_code == 403
    rejected = await d.t.made("marketer", "POST", path, {"note": "Too early"})
    assert (rejected["status"], rejected["plan"]["status"], rejected["note"]) == (
        "rejected",
        "rejected",
        "Too early",
    )
    assert rejected["outcome"]["entries_created"] == 0
    assert rejected["steps"]["calendar"] == {
        "status": "done",
        "note": "Rejected: nothing was added to the calendar",
    }
    assert await d.entries() == []
    # The month is free again; without a strategy a marketer approves alone.
    again = await ask(d)
    assert (await run_kit(test_db, d, again["id"], Team())).status == "ready"
    done_ = await d.t.made("marketer", "POST", f"/month-kits/{again['id']}/approve", {})
    assert done_["outcome"] == {
        "ideas_accepted": 0,
        "strategy_approved": False,
        "entries_created": 2,
    }
    assert len(await d.entries()) == 2


@pytest.mark.usefixtures("active_strategist")
async def test_an_approved_strategy_is_kept_and_a_rejected_draft_is_rewritten(
    client: AsyncClient, test_db: DbHandles
) -> None:
    d = await desk(client, test_db)
    # NEXT is covered by a strategy people approved: its pillars are used, none is drafted.
    await approved_strategy(d.t, NEXT.isoformat(), monthly.last_of(NEXT).isoformat())
    covered = await ask(d, month=day(10, NEXT))

    class NextMonth(Team):
        @staticmethod
        def _item(given: dict[str, Any], key: str, n: int, channel: str, **more: Any) -> Any:
            return Team._item(given, key, n, channel, **more) | {"day": day(n, NEXT)}

    provider = NextMonth()
    assert (await run_kit(test_db, d, covered["id"], provider)).status == "ready"
    assert "StrategyDraft" not in provider.seen
    kit = await shown(d, covered["id"])
    assert kit["steps"]["strategy"] == {"status": "skipped", "note": svc.STRATEGY_COVERS}
    # The approved strategy's theme names, so the plan's posts read "Destinations".
    assert kit["pillar_names"] == {"destinations": "Destinations", "travel_tips": "Travel tips"}
    assert kit["plan"]["items"]
    assert all(not i["issues"] for i in kit["plan"]["items"])

    # MONTH: the first kit is rejected, so its strategy goes back to a draft; the next kit
    # rewrites that draft instead of being refused.
    first = await ask(d)
    assert (await run_kit(test_db, d, first["id"], Team())).status == "ready"
    rejected = await d.t.made("owner", "POST", f"/month-kits/{first['id']}/reject", {})
    assert (rejected["strategy"]["status"], rejected["plan"]["status"]) == ("draft", "rejected")
    second = await ask(d)
    assert (
        await run_kit(test_db, d, second["id"], Team(pillars=("stays", "food", "news")))
    ).status == "ready"
    kit = await shown(d, second["id"])
    assert kit["strategy"]["id"] == rejected["strategy"]["id"]
    assert (kit["strategy"]["status"], kit["strategy"]["version"]) == ("in_review", 1)
    assert [p["key"] for p in kit["strategy"]["pillars"]] == ["stays", "food", "news"]
    assert [i["pillar_key"] for i in kit["plan"]["items"]] == ["stays", "food", "news"]


@pytest.mark.usefixtures("active_strategist")
async def test_a_kit_whose_calendar_fails_still_offers_its_strategy_and_fails_with_nothing(
    client: AsyncClient, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = await desk(client, test_db)
    asked = await ask(d)
    assert (await run_kit(test_db, d, asked["id"], Team(plan=False))).status == "ready"
    kit = await shown(d, asked["id"])
    assert kit["steps"]["calendar"]["status"] == "failed"
    assert kit["plan"]["status"] == "escalated"
    approved = await d.t.made("owner", "POST", f"/month-kits/{asked['id']}/approve", {})
    assert approved["outcome"] == {
        "ideas_accepted": 0,
        "strategy_approved": True,
        "entries_created": 0,
    }
    assert approved["plan"]["status"] == "rejected"
    assert await d.entries() == []

    # Next month: the strategist is off too, so nothing waits and the kit fails, saying why.
    use_strategist(monkeypatch, active=False)
    nothing = await ask(d, month=day(10, NEXT))
    step = await run_kit(test_db, d, nothing["id"], Team(plan=False))
    assert step.status == "failed"
    kit = await shown(d, nothing["id"])
    assert kit["reason"] is not None
    # Its plan stops waiting for a person too: one status on every page.
    assert kit["plan"]["status"] == "failed"
    assert kit["plan"]["reason"] == kit["reason"]
    waiting = (
        await d.t.call("owner", "GET", "/monthly-plans?status=escalated&status=proposed")
    ).json()
    assert kit["plan"]["id"] not in {p["id"] for p in waiting}
    assert (await audited(test_db, d, nothing["id"]))[-1] == "month_kit.failed"
    path = f"/month-kits/{nothing['id']}/approve"
    assert problem(await d.t.call("owner", "POST", path, {})) == (409, "kit_failed")
    # A failed kit no longer holds the month.
    assert (await ask(d, month=day(10, NEXT)))["status"] == "requested"


async def test_month_kits_stay_inside_their_organization(
    client: AsyncClient, test_db: DbHandles
) -> None:
    d = await desk(client, test_db)
    asked = await ask(d)
    other = await desk(client, test_db)
    for method, path in (
        ("GET", f"/month-kits/{asked['id']}"),
        ("POST", f"/month-kits/{asked['id']}/approve"),
        ("POST", f"/month-kits/{asked['id']}/reject"),
    ):
        r = await other.t.call("owner", method, path, {} if method == "POST" else None)
        assert r.status_code == 404, (method, path, r.text)
    assert await other.rows("/month-kits") == []
    theirs = {**{"month": day(10), "entries_wanted": 4}, "objective_id": d.t.objective}
    assert problem(await other.t.call("owner", "POST", "/month-kits", theirs)) == (
        422,
        "objective_not_found",
    )
    # Another organization's session cannot see the row at all (row-level security).
    async with tenant_session(other.system, test_db.app_maker) as session:
        assert await session.get(MonthKit, UUID(asked["id"])) is None
    # A signed-in stranger with no membership is refused.
    stranger = new_sub()
    await new_org(client, stranger)
    r = await client.get(f"{d.t.base}/month-kits/{asked['id']}", headers=auth(stranger))
    assert r.status_code in (403, 404)


@pytest.mark.usefixtures("active_strategist")
async def test_a_strategy_approved_on_the_strategy_page_shows_on_the_month_plan(
    client: AsyncClient, test_db: DbHandles
) -> None:
    d = await desk(client, test_db)
    asked = await ask(d)
    assert (await run_kit(test_db, d, asked["id"], Team())).status == "ready"
    kit = await shown(d, asked["id"])
    assert kit["steps"]["strategy"]["note"] == "2 themes to approve"
    strategy = kit["strategy"]["id"]
    await d.t.made("owner", "POST", f"/strategies/{strategy}/status", {"status": "approved"})
    kit = await shown(d, asked["id"])
    assert kit["steps"]["strategy"] == {"status": "done", "note": svc.ELSEWHERE["approved"]}
    assert kit["needs_strategy_approval"] is False
    applied = await d.t.made("owner", "POST", f"/month-kits/{asked['id']}/approve", {})
    assert applied["outcome"]["strategy_approved"] is False
    assert applied["steps"]["strategy"]["note"] == svc.ELSEWHERE["approved"]
