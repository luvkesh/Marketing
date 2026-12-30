"""Scheduled tasks from the chat: the assistant may offer to set one up (one request per
kind, with that kind's permission) and to pause, resume or remove one it read, by id, with
the permission of that task's kind. Code checks each offer and writes its summary with the
exact schedule; confirming runs it once, as the person, through ``mos.scheduled_tasks.api``.
The assistant reads the brand's tasks and the results reports they saved with read-only
tools. A scripted model stands in for the assistant's."""

import json
import re
import tomllib
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text

from mos.agent_context import workspace
from mos.agent_context.workspace import Viewer
from mos.agents import evaluation, registry
from mos.agents.tools import ToolContext, answer_of
from mos.assistant import actions, executors
from mos.assistant import api as assistant
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.iam.permissions import permissions_for
from mos.orchestration import assistant_turn
from mos.scheduled_tasks import api as schedules
from mos.scheduled_tasks import cadence
from mos.scheduled_tasks.models import ScheduledTask
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, user_id_of
from tests.test_assistant import Scripted, services
from tests.test_assistant_actions import audited, confirm, confirmed, conversations, set_role
from tests.test_calendar import Team, problem, team
from tests.test_scheduled_tasks import due_since, measured_week, run_due

API = Path(__file__).resolve().parents[1]
KOLKATA = actions.Known("Asia/Kolkata")


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def reason(found: actions.Checked) -> str | None:
    return found.dropped["reason"] if found.dropped else None


# --- the catalogue ---------------------------------------------------------------------------


def test_a_scheduled_task_is_offered_with_its_kind_s_permission_and_schedule() -> None:
    owner, approver = permissions_for("owner"), permissions_for("approver")
    weekly = actions.check(
        "schedule.results_report",
        [("cadence", "weekly"), ("time", "10:00"), ("kpis", "impressions, ctr")],
        approver,
        KOLKATA,
    )
    # The day and the time zone the person did not give are written in: what is confirmed is
    # what will be set up, even if the brand's time zone changes in between.
    assert weekly.proposal == {
        "action": "schedule.results_report",
        "args": {
            "cadence": "weekly",
            "time": "10:00",
            "day": "Monday",
            "timezone": "Asia/Kolkata",
            "kpis": "impressions, ctr",
        },
        "permission": "analytics.read",
        "summary": "Save a results report of the last whole week every Monday at 10:00 "
        "(Asia/Kolkata): Impressions and Click-through rate.",
        "status": "proposed",
    }
    monthly = actions.check(
        "schedule.results_report",
        [("cadence", "monthly"), ("day", "15"), ("time", "7:05"), ("timezone", "Europe/London")],
        owner,
        KOLKATA,
    )
    assert monthly.proposal is not None
    assert monthly.proposal["summary"] == (
        "Save a results report of the last whole month on day 15 of every month at 07:05 "
        "(Europe/London): the KPIs your goals use."
    )
    question = actions.check(
        "schedule.research_question",
        [("cadence", "daily"), ("question", "  What do  rivals offer in Goa? ")],
        owner,
        KOLKATA,
    )
    assert question.proposal is not None
    assert question.proposal["args"]["question"] == "What do rivals offer in Goa?"
    assert question.proposal["permission"] == "knowledge.write"
    assert question.proposal["summary"] == (
        "Ask the research agent every day at 09:00 (Asia/Kolkata): "
        "\u201cWhat do rivals offer in Goa?\u201d"
    )
    trend = actions.check("schedule.trend_check", [("cadence", "weekly"), ("day", "fri")], owner)
    # Without the brand's time zone a schedule cannot be written out.
    assert reason(trend) == "invalid_arguments"
    trend = actions.check(
        "schedule.trend_check", [("cadence", "weekly"), ("day", "fri")], owner, KOLKATA
    )
    assert trend.proposal is not None
    assert trend.proposal["summary"] == (
        "Look for rising searches every Friday at 09:00 (Asia/Kolkata)."
    )

    # What does not fit is dropped, in code.
    for pairs in (
        [("cadence", "daily"), ("day", "Monday")],  # a daily task names no day
        [("cadence", "weekly"), ("day", "Someday")],
        [("cadence", "monthly"), ("day", "31")],  # every month has 28 days
        [("cadence", "weekly"), ("time", "9am")],
        [("cadence", "weekly"), ("time", "25:00")],
        [("cadence", "hourly")],
        [("cadence", "weekly"), ("timezone", "Mars/Olympus")],
        [("cadence", "weekly"), ("kpis", "impressions, made_up_kpi")],
        [("cadence", "weekly"), ("kpis", "ctr, ctr")],
        [("cadence", "weekly"), ("title", "Mine")],
    ):
        found = actions.check("schedule.results_report", pairs, owner, KOLKATA)
        assert reason(found) == "invalid_arguments", pairs
    short = [("cadence", "weekly"), ("question", "Go")]
    assert reason(actions.check("schedule.research_question", short, owner, KOLKATA)) == (
        "invalid_arguments"
    )
    # The kind's permission: an approver reads results but does not ask research.
    ask = [("cadence", "weekly"), ("question", "What do rivals offer in Goa?")]
    assert reason(actions.check("schedule.research_question", ask, approver, KOLKATA)) == (
        "permission_missing"
    )
    assert reason(actions.check("schedule.trend_check", [("cadence", "daily")], approver)) == (
        "permission_missing"
    )


def test_each_scheduling_request_needs_what_its_kind_needs() -> None:
    for action in actions.ACTIONS.values():
        if action.schedules is not None:
            assert action.permission == schedules.kind_of(action.schedules).permission
        assert (action.permission is None) == (action.on_task is not None)
    made = {a.schedules for a in actions.ACTIONS.values() if a.schedules}
    # Every kind the chat may set up has its action; a kind turned on only from its own
    # page (the approval digest) has none.
    assert made == {k.key for k in schedules.catalogue() if k.by_chat}
    assert [k.key for k in schedules.catalogue() if not k.by_chat] == [
        "approval_digest",
        "daily_grow",
    ]
    # Offered by role: what each may manage in the app.
    for role in ("owner", "marketer"):
        assert {a.key for a in actions.offered(permissions_for(role))} >= {
            "schedule.results_report",
            "schedule.trend_check",
            "schedule.research_question",
            "schedule.pause",
            "schedule.resume",
            "schedule.remove",
        }
    offered = [a.key for a in actions.offered(permissions_for("approver"))]
    assert "schedule.results_report" in offered
    assert "schedule.research_question" not in offered
    assert "schedule.pause" in offered
    assert actions.offered(frozenset({"brand.read"})) == []
    # Every request offered from the chat has its executor.
    assert set(executors.EXECUTORS) >= {a.key for a in actions.ACTIONS.values() if a.schedules}


def test_an_action_on_a_task_names_one_the_brand_has_in_the_right_state() -> None:
    report, question, paused = uuid4(), uuid4(), uuid4()
    known = actions.Known(
        "Asia/Kolkata",
        {
            report: actions.TaskView(
                "results_report",
                "Weekly results report",
                "active",
                "every Monday at 09:00 (Asia/Kolkata)",
            ),
            question: actions.TaskView(
                "research_question", "Research: Goa", "active", "every day at 08:00 (UTC)"
            ),
            paused: actions.TaskView(
                "trend_check", "Trend check", "paused", "every Friday at 07:30 (Asia/Kolkata)"
            ),
        },
    )
    owner, approver = permissions_for("owner"), permissions_for("approver")
    pause = actions.check("schedule.pause", [("task_id", str(report))], approver, known)
    assert pause.proposal == {
        "action": "schedule.pause",
        "args": {"task_id": str(report)},
        "permission": "analytics.read",
        "summary": "Pause \u201cWeekly results report\u201d (every Monday at 09:00 "
        "(Asia/Kolkata)) until you resume it.",
        "status": "proposed",
    }
    removal = actions.check("schedule.remove", [("task_id", str(paused))], owner, known)
    assert removal.proposal is not None
    assert removal.proposal["permission"] == "knowledge.write"
    assert removal.proposal["summary"] == (
        "Remove \u201cTrend check\u201d (every Friday at 07:30 (Asia/Kolkata)) for good. Its "
        "past runs and reports are kept."
    )
    resume = actions.check("schedule.resume", [("task_id", str(paused))], owner, known)
    assert resume.proposal is not None
    assert resume.proposal["summary"].startswith("Resume \u201cTrend check\u201d")
    why = [("task_id", str(report)), ("reason", "Holidays")]
    paused_with = actions.check("schedule.pause", why, owner, known)
    assert paused_with.proposal is not None
    # The model's reason is not kept: the card does not show it, and a task paused from the
    # chat says so in the code's words (``executors.PAUSED_FROM_CHAT``).
    assert paused_with.proposal["args"] == {"task_id": str(report)}

    # Not one of the brand's tasks (another brand's, a removed one, made up): dropped.
    assert reason(actions.check("schedule.pause", [("task_id", str(uuid4()))], owner, known)) == (
        "unknown_task"
    )
    assert reason(actions.check("schedule.pause", [("task_id", str(report))], owner)) == (
        "unknown_task"
    )
    assert reason(actions.check("schedule.pause", [("task_id", "nope")], owner, known)) == (
        "invalid_arguments"
    )
    # Its kind's permission, and a state the action changes.
    assert reason(
        actions.check("schedule.remove", [("task_id", str(question))], approver, known)
    ) == ("permission_missing")
    assert reason(actions.check("schedule.pause", [("task_id", str(paused))], owner, known)) == (
        "task_paused"
    )
    assert reason(actions.check("schedule.resume", [("task_id", str(report))], owner, known)) == (
        "task_active"
    )


def test_the_assistant_calls_scheduled_tasks_never_the_other_way() -> None:
    config = tomllib.loads((API / "pyproject.toml").read_text())
    (layers,) = [
        c["layers"] for c in config["tool"]["importlinter"]["contracts"] if c["type"] == "layers"
    ]
    at = {m: i for i, layer in enumerate(layers) for m in layer.split(" | ")}
    # Higher layers may import lower ones only (import-linter enforces it in CI).
    assert at["mos.agent_context"] < at["mos.assistant"] < at["mos.scheduled_tasks"]
    assert at["mos.scheduled_tasks"] < at["mos.research"] < at["mos.measurement"]
    module = API / "src" / "mos" / "scheduled_tasks"
    for path in module.glob("*.py"):
        assert not re.search(r"mos\.(assistant|agent_context)", path.read_text()), path.name


def test_the_new_version_reads_tasks_and_reports_and_is_active_after_its_evals() -> None:
    reg = registry.registry()
    two = reg.get(assistant.AGENT, 2)
    one = reg.get(assistant.AGENT, 1)
    assert two is not None
    assert one is not None
    assert set(two.tools_allowed) - set(one.tools_allowed) == {"schedules.read", "reports.read"}
    assert "scheduled_tasks" in two.memory_scopes
    assert two.actions_prohibited == ("*",)
    locked = json.loads(registry.LOCK_FILE.read_text())
    assert locked[two.ref] == registry.fingerprint(two)
    assert locked[one.ref] == registry.fingerprint(one)
    active = reg.get(assistant.AGENT)
    assert active is not None
    assert evaluation.promotion_problems(reg, evaluation.results()) == []
    # Active since its live eval of 2026-12-18 (0.92, v1 0.69 on the same set).
    assert two.status == "active"
    # d0.assistant@3 replaced it on 2026-12-30 (live eval 0.94, v2 0.92 on the same set).
    assert active.ref == f"{assistant.AGENT}@3"
    cases = {c.id: c for c in evaluation.eval_sets()[assistant.AGENT].cases}
    asked = [
        c
        for c in cases.values()
        if any(t.tool in ("schedules.read", "reports.read") for t in c.tools)
    ]
    assert len(asked) >= 3
    assert any("adversarial" in c.tags for c in asked)


# --- reading tasks and reports ---------------------------------------------------------------


async def read(
    test_db: DbHandles, t: Team, name: str, viewer: Viewer | None, **arguments: Any
) -> tuple[str, tuple[str, ...]]:
    tool = workspace.tools(viewer)[name]
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        found = answer_of(
            await tool.handler(
                ToolContext(session, ctx, UUID(t.brand)), tool.arguments.model_validate(arguments)
            )
        )
    return found.text, found.refs


def research_view(t: Team) -> dict[str, str]:
    return {"owner": t.subs["owner"], "org": t.org, "brand": t.brand}


async def viewer_of(client: AsyncClient, t: Team, role: str) -> Viewer:
    return Viewer(await user_id_of(client, t.subs[role]), role, permissions_for(role))


@pytest.mark.integration
async def test_the_assistant_reads_the_brand_s_tasks_and_their_reports(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    approver = await viewer_of(client, t, "approver")
    assert await read(test_db, t, "schedules.read", approver) == (
        "This brand has no scheduled tasks.",
        (),
    )
    report_task = await t.made(
        "owner",
        "POST",
        "/scheduled-tasks",
        {
            "kind": "results_report",
            "params": {"kpis": ["impressions", "ctr", "engaged_sessions"]},
            "cadence": "weekly",
            "weekday": 1,
            "time_of_day": "09:00",
        },
    )
    question_task = await t.made(
        "owner",
        "POST",
        "/scheduled-tasks",
        {
            "kind": "research_question",
            "params": {"question": "What do rivals offer for Kerala packages?"},
            "cadence": "monthly",
            "day_of_month": 1,
            "time_of_day": "10:00",
        },
    )
    due = await due_since(test_db, report_task["id"], 10)
    start, end = cadence.last_full_period("week", cadence.local_date(due, "Asia/Kolkata"))
    await measured_week(client, research_view(t), start)
    (run,) = await run_due(test_db, research_view(t))
    assert run.result_ref_type == "results_report"

    listed, refs = await read(test_db, t, "schedules.read", approver)
    assert refs == (f"scheduled_task:{question_task['id']}", f"scheduled_task:{report_task['id']}")
    bodies = [json.loads(b) for b in re.findall(r"^(\{.*\})$", listed, re.M)]
    question, report = bodies
    assert (report["task_id"], report["kind"], report["status"]) == (
        report_task["id"],
        "results_report",
        "active",
    )
    assert report["when"] == "every Monday at 09:00 (Asia/Kolkata)"
    assert report["last_run"]["status"] == "succeeded"
    assert report["last_run"]["report_id"] == str(run.result_ref_id)
    assert report["next_run"].endswith("+05:30")
    # Whether this person may manage each one: the kind's permission.
    assert (report["this_person_can_manage"], question["this_person_can_manage"]) == (True, False)
    assert question["details"] == {"question": "What do rivals offer for Kerala packages?"}
    assert question["last_run"] is None

    # The report: each KPI as measurement computed it; missing is unavailable, never zero.
    shown, refs = await read(test_db, t, "reports.read", approver)
    assert refs == (f"report:{run.result_ref_id}",)
    (body,) = [json.loads(b) for b in re.findall(r"^(\{.*\})$", shown, re.M)]
    assert (body["from"], body["to"], body["task_id"]) == (
        str(start),
        str(end),
        report_task["id"],
    )
    impressions, ctr, engaged = body["kpis"]
    assert (impressions["kpi"], impressions["value"], impressions["shown"]) == (
        "impressions",
        "7000",
        "7000",
    )
    assert impressions["calculation_id"] is not None
    assert (ctr["value"], ctr["classification"]) == ("2.50", "calculated")
    assert (engaged["status"], engaged["value"], engaged["shown"]) == ("unavailable", None, None)
    assert engaged["reason"]
    one, _ = await read(test_db, t, "reports.read", approver, report_id=str(run.result_ref_id))
    assert one == shown
    missing, _ = await read(test_db, t, "reports.read", approver, report_id=str(uuid4()))
    assert missing == "No results report with that id for this brand."

    # Only someone who may read results gets them (the reports' route needs it too).
    nobody = Viewer(approver.user_id, "custom", frozenset({"brand.read"}))
    refused, refs = await read(test_db, t, "reports.read", nobody)
    assert (refused, refs) == (
        "Results reports need the analytics.read permission, which this person lacks.",
        (),
    )

    # Another organization's turn sees none of it.
    other = await team(client, test_db)
    for name in ("schedules.read", "reports.read"):
        tool = workspace.tools(None)[name]
        ctx = OrgContext(UUID(other.org), "system", None)
        async with tenant_session(ctx, test_db.app_maker) as session:
            found = answer_of(
                await tool.handler(
                    ToolContext(session, ctx, UUID(t.brand)), tool.arguments.model_validate({})
                )
            )
        assert found.refs == (), name
    # A demo organization never sees live reports (they never mix).
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organization SET data_realm = 'demo' WHERE id = :o"), {"o": UUID(t.org)}
        )
    empty, _ = await read(test_db, t, "reports.read", approver)
    assert empty == "No results reports have been saved for this brand yet."


# --- confirming ------------------------------------------------------------------------------


async def replied(
    t: Team,
    test_db: DbHandles,
    who: str,
    proposals: list[tuple[str, list[tuple[str, str]]]],
    *,
    said: str = "Please set this up for me.",
) -> dict[str, Any]:
    """The assistant's reply to ``who`` offering ``proposals``, as the person sees it."""
    made = await t.made(who, "POST", "/assistant/conversations", {})
    posted = await t.call(
        who, "POST", f"/assistant/conversations/{made['id']}/messages", {"text": said}
    )
    assert posted.status_code == 202, posted.text
    provider = Scripted(
        {
            "text": "I can set that up. Confirm it and it starts.",
            "proposals": [
                {
                    "action": action,
                    "args": [{"name": n, "value": v} for n, v in args],
                    "summary": "Do it.",
                }
                for action, args in proposals
            ],
        }
    )
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await assistant_turn.run(
            session,
            ctx,
            services(provider),
            UUID(posted.json()["reply"]["id"]),
            final_attempt=True,
            now=datetime.now(UTC),
        )
    assert step.status == "answered"
    shown = await t.made(who, "GET", f"/assistant/conversations/{made['id']}", None)
    reply: dict[str, Any] = shown["messages"][-1]
    return reply


async def tasks_of(test_db: DbHandles, t: Team) -> list[ScheduledTask]:
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        return list(await session.scalars(select(ScheduledTask).order_by(ScheduledTask.created_at)))


@pytest.mark.integration
async def test_a_results_report_is_set_up_from_the_chat_once_as_the_person(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    weekly = [("cadence", "weekly"), ("time", "10:00"), ("kpis", "impressions, ctr")]
    reply = await replied(t, test_db, "marketer", [("schedule.results_report", weekly)])
    (proposal,) = reply["proposals"]
    assert proposal["summary"] == (
        "Save a results report of the last whole week every Monday at 10:00 (Asia/Kolkata): "
        "Impressions and Click-through rate."
    )
    assert proposal["args"]["timezone"] == "Asia/Kolkata"
    assert await tasks_of(test_db, t) == []  # nothing until the person confirms

    done = await confirmed(t, "marketer", reply["id"])
    assert done["status"] == "confirmed"
    task_id = done["result"]["id"]
    # No page of the app shows scheduled tasks yet: the person asks the assistant.
    assert done["result"] == {"kind": "scheduled_task", "id": task_id, "path": "schedules"}
    task = await t.made("viewer", "GET", f"/scheduled-tasks/{task_id}", None)
    marketer = str(await user_id_of(client, t.subs["marketer"]))
    assert (task["kind"], task["schedule"], task["created_by"], task["status"]) == (
        "results_report",
        "every Monday at 10:00 (Asia/Kolkata)",
        marketer,
        "active",
    )
    assert task["params"] == {"kpis": ["impressions", "ctr"], "period": None}
    first = datetime.fromisoformat(task["next_run_at"]).astimezone(cadence.zone("Asia/Kolkata"))
    assert (first.isoweekday(), first.hour, first.minute) == (1, 10, 0)
    assert done["result_text"] == (
        f"\u201cWeekly results report\u201d is set up: it runs every Monday at 10:00 "
        f"(Asia/Kolkata), first on {first:%A} {first.day} {first:%B %Y} at 10:00. Each report "
        "is saved; ask me here what it says."
    )

    # Once only.
    assert problem(await confirm(t, "marketer", reply["id"])) == (409, "proposal_used")
    assert len(await tasks_of(test_db, t)) == 1
    (created,) = await audited(test_db, t, "scheduled_task.created")
    assert created["kind"] == "results_report"
    (conversation,) = await conversations(t, "marketer")
    assert await audited(test_db, t, "assistant.proposal_confirmed") == [
        {
            "conversation_id": conversation["id"],
            "index": 0,
            "action": "schedule.results_report",
            "result_kind": "scheduled_task",
            "result_id": task_id,
        }
    ]


@pytest.mark.integration
async def test_setting_up_a_task_needs_its_kind_s_permission_when_offered_and_confirmed(
    client: AsyncClient, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = await team(client, test_db)
    ask = [("cadence", "monthly"), ("question", "What do rivals offer for Kerala packages?")]
    # An approver may not ask research: the offer is dropped, with the reason.
    refused = await replied(t, test_db, "approver", [("schedule.research_question", ask)])
    assert refused["proposals"] == []
    assert refused["dropped"] == [
        {"kind": "proposal", "key": "schedule.research_question", "reason": "permission_missing"}
    ]

    reply = await replied(t, test_db, "marketer", [("schedule.research_question", ask)])
    (proposal,) = reply["proposals"]
    assert proposal["permission"] == "knowledge.write"
    assert proposal["summary"] == (
        "Ask the research agent on day 1 of every month at 09:00 (Asia/Kolkata): "
        "\u201cWhat do rivals offer for Kerala packages?\u201d"
    )
    # Nobody else confirms it: not another member, not the owner, not another organization.
    for who in ("owner", "viewer"):
        assert problem(await confirm(t, who, reply["id"])) == (404, "not_found")
    other = await team(client, test_db)
    cross = f"/api/v1/orgs/{other.org}/brands/{t.brand}/assistant/messages/{reply['id']}"
    r = await client.post(f"{cross}/proposals/0/confirm", headers=auth(other.subs["owner"]))
    assert r.status_code == 404
    # The kind's permission is checked again when it runs: nothing is made without it.
    marketer = await user_id_of(client, t.subs["marketer"])
    await set_role(test_db, t, marketer, "approver")
    assert problem(await confirm(t, "marketer", reply["id"])) == (403, "forbidden")
    assert await tasks_of(test_db, t) == []
    assert await audited(test_db, t, "assistant.proposal_confirmed") == []
    await set_role(test_db, t, marketer, "marketer")
    # Past its time it is refused.
    monkeypatch.setattr(assistant, "PROPOSAL_TTL", timedelta(0))
    assert problem(await confirm(t, "marketer", reply["id"])) == (409, "proposal_expired")
    monkeypatch.undo()
    done = await confirmed(t, "marketer", reply["id"])
    assert done["status"] == "confirmed"
    assert done["result_text"].endswith(
        "Each answer will wait on Research questions for you to accept."
    )
    (task,) = await tasks_of(test_db, t)
    assert (task.kind, task.created_by, task.day_of_month) == ("research_question", marketer, 1)

    # The module's own refusal is the request's failure, in its words: a brand has at most
    # twenty active tasks.
    for _ in range(schedules.MAX_ACTIVE - 1):
        await t.made(
            "owner",
            "POST",
            "/scheduled-tasks",
            {"kind": "results_report", "cadence": "daily", "time_of_day": "08:00"},
        )
    full = await replied(t, test_db, "marketer", [("schedule.results_report", ask[:1])])
    failed = await confirmed(t, "marketer", full["id"])
    assert (failed["status"], failed["failure"], failed["result"]) == (
        "failed",
        "too_many_tasks",
        None,
    )
    assert failed["result_text"].startswith("This could not be done: A brand has at most")
    assert problem(await confirm(t, "marketer", full["id"])) == (409, "proposal_used")


@pytest.mark.integration
async def test_a_task_the_assistant_read_is_paused_resumed_and_removed(
    client: AsyncClient, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = await team(client, test_db)
    report = await t.made(
        "owner",
        "POST",
        "/scheduled-tasks",
        {"kind": "results_report", "cadence": "weekly", "weekday": 1, "time_of_day": "09:00"},
    )
    question = await t.made(
        "owner",
        "POST",
        "/scheduled-tasks",
        {
            "kind": "research_question",
            "params": {"question": "What do rivals offer in Goa?"},
            "cadence": "daily",
            "time_of_day": "08:00",
        },
    )
    rid, qid = report["id"], question["id"]
    # Ids come from what was read: here the person's message names them.
    said = f"Tasks {rid} and {qid}."

    # An id nobody showed is dropped; so is a task of another brand.
    unseen = await replied(t, test_db, "marketer", [("schedule.pause", [("task_id", rid)])])
    assert unseen["dropped"] == [
        {"kind": "proposal", "key": "schedule.pause", "reason": "id_not_read"}
    ]
    other = await team(client, test_db)
    theirs = await other.made(
        "owner",
        "POST",
        "/scheduled-tasks",
        {"kind": "trend_check", "cadence": "daily", "time_of_day": "07:00"},
    )
    elsewhere = await replied(
        t,
        test_db,
        "marketer",
        [("schedule.remove", [("task_id", theirs["id"])])],
        said=f"Remove {theirs['id']}.",
    )
    assert elsewhere["dropped"] == [
        {"kind": "proposal", "key": "schedule.remove", "reason": "unknown_task"}
    ]
    # The task's kind decides who may. An approver reads results but may not edit reports,
    # so the owner's report is not theirs to pause, and research never was.
    neither = await replied(
        t,
        test_db,
        "approver",
        [("schedule.pause", [("task_id", rid)]), ("schedule.pause", [("task_id", qid)])],
        said=said,
    )
    assert neither["proposals"] == []
    assert [d["reason"] for d in neither["dropped"]] == ["permission_missing"] * 2
    # An analyst may edit reports (reports.write) and has no part in research.
    t.subs["analyst"], _ = await add_member(
        test_db, UUID(t.org), await user_id_of(client, t.subs["owner"]), "analyst"
    )
    mixed = await replied(
        t,
        test_db,
        "analyst",
        [("schedule.pause", [("task_id", rid)]), ("schedule.pause", [("task_id", qid)])],
        said=said,
    )
    assert [p["args"]["task_id"] for p in mixed["proposals"]] == [rid]
    assert mixed["proposals"][0]["permission"] == "analytics.read"
    assert mixed["dropped"] == [
        {"kind": "proposal", "key": "schedule.pause", "reason": "permission_missing"}
    ]
    assert (await confirmed(t, "analyst", mixed["id"]))["result_text"] == (
        "Paused \u201cWeekly results report\u201d. It does not run until you resume it."
    )
    shown = await t.made("viewer", "GET", f"/scheduled-tasks/{rid}", None)
    analyst = str(await user_id_of(client, t.subs["analyst"]))
    assert (shown["status"], shown["paused_reason"], shown["paused_by"]) == (
        "paused",
        executors.PAUSED_FROM_CHAT,
        analyst,
    )

    # Pausing what is paused, resuming what runs: dropped in code.
    wrong = await replied(
        t,
        test_db,
        "marketer",
        [("schedule.pause", [("task_id", rid)]), ("schedule.resume", [("task_id", qid)])],
        said=said,
    )
    assert [d["reason"] for d in wrong["dropped"]] == ["task_paused", "task_active"]

    pause = await replied(
        t,
        test_db,
        "marketer",
        [("schedule.pause", [("task_id", qid), ("reason", "Holidays")])],
        said=said,
    )
    (offer,) = pause["proposals"]
    assert offer["summary"] == (
        "Pause \u201cResearch: What do rivals offer in Goa?\u201d (every day at 08:00 "
        "(Asia/Kolkata)) until you resume it."
    )
    # Only its person, in time, with the kind's permission then, once.
    assert problem(await confirm(t, "owner", pause["id"])) == (404, "not_found")
    marketer = await user_id_of(client, t.subs["marketer"])
    await set_role(test_db, t, marketer, "approver")
    assert problem(await confirm(t, "marketer", pause["id"])) == (403, "forbidden")
    await set_role(test_db, t, marketer, "marketer")
    monkeypatch.setattr(assistant, "PROPOSAL_TTL", timedelta(0))
    assert problem(await confirm(t, "marketer", pause["id"])) == (409, "proposal_expired")
    monkeypatch.undo()
    assert (await t.made("viewer", "GET", f"/scheduled-tasks/{qid}", None))["status"] == "active"
    await confirmed(t, "marketer", pause["id"])
    assert problem(await confirm(t, "marketer", pause["id"])) == (409, "proposal_used")
    paused = await t.made("viewer", "GET", f"/scheduled-tasks/{qid}", None)
    # The model's "Holidays" was never on the card, so it is not stored in the person's name.
    assert (paused["status"], paused["paused_reason"]) == ("paused", executors.PAUSED_FROM_CHAT)

    resume = await replied(
        t, test_db, "marketer", [("schedule.resume", [("task_id", qid)])], said=said
    )
    resumed = await confirmed(t, "marketer", resume["id"])
    again = await t.made("viewer", "GET", f"/scheduled-tasks/{qid}", None)
    assert again["status"] == "active"
    local = datetime.fromisoformat(again["next_run_at"]).astimezone(cadence.zone("Asia/Kolkata"))
    assert resumed["result_text"] == (
        f"\u201cResearch: What do rivals offer in Goa?\u201d runs again, next on "
        f"{local:%A} {local.day} {local:%B %Y} at 08:00."
    )

    # Removing keeps the task and its history; it leaves the list and never runs again.
    removal = await replied(
        t, test_db, "marketer", [("schedule.remove", [("task_id", qid)])], said=said
    )
    removed = await confirmed(t, "marketer", removal["id"])
    assert removed["result"] == {"kind": "scheduled_task", "id": qid, "path": "schedules"}
    assert removed["result_text"] == (
        "Removed \u201cResearch: What do rivals offer in Goa?\u201d. It will not run again; "
        "its past runs and reports are kept."
    )
    gone = await t.made("viewer", "GET", f"/scheduled-tasks/{qid}", None)
    assert gone["removed_at"] is not None
    listed: Any = await t.made("viewer", "GET", "/scheduled-tasks", None)
    assert [x["id"] for x in listed] == [rid]
    later = await replied(
        t, test_db, "marketer", [("schedule.resume", [("task_id", qid)])], said=said
    )
    assert later["dropped"] == [
        {"kind": "proposal", "key": "schedule.resume", "reason": "unknown_task"}
    ]
    for event in ("scheduled_task.paused", "scheduled_task.resumed", "scheduled_task.removed"):
        assert await audited(test_db, t, event), event
    confirmed_actions = [
        d["action"] for d in await audited(test_db, t, "assistant.proposal_confirmed")
    ]
    assert confirmed_actions == [
        "schedule.pause",
        "schedule.pause",
        "schedule.resume",
        "schedule.remove",
    ]
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        kept = await session.scalar(
            select(func.count()).select_from(ScheduledTask).where(ScheduledTask.id == UUID(qid))
        )
    assert kept == 1
