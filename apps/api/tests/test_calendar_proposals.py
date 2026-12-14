"""AI agents' calendar changes (backlog 3.5.3): proposals or direct changes under
``calendar.revise_future``; nothing within 48 hours changes without a person."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.agents import registry
from mos.agents.definition import AgentDefinition
from mos.agents.models import AgentExecution
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.governance.models import Approval
from mos.iam.permissions import permissions_for
from mos.planning import proposals as svc
from mos.planning.models import CalendarChangeProposal
from tests import helpers
from tests.conftest import DbHandles
from tests.helpers import make_client, user_id_of
from tests.test_calendar import Team, problem, team

pytestmark = pytest.mark.integration

AGENT = "d7.content_strategist"
# The test entries are planned for 5 January 2027, 10:00 in Asia/Kolkata (04:30 UTC).
WEEK_AHEAD = datetime(2026, 12, 29, tzinfo=UTC)
DAY_BEFORE = datetime(2027, 1, 4, 6, 0, tzinfo=UTC)


def strategist(*requested: str) -> registry.Registry:
    source = registry.DEFINITIONS_DIR / "analytics" / "d10.data_analyst.v1.yaml"
    base = yaml.safe_load(source.read_text())
    definition = AgentDefinition.model_validate(
        {
            **base,
            "id": AGENT,
            "department": "content_strategy",
            "actions_requested": list(requested),
            "actions_prohibited": ["ads.*", "content.*"],
        }
    )
    return registry.Registry([definition])


DELEGATED = strategist("calendar.revise_future")


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


class Desk:
    """A team with an agent run that proposes calendar changes."""

    def __init__(self, t: Team, test_db: DbHandles, run_id: UUID, owner_id: UUID) -> None:
        self.t, self.test_db = t, test_db
        self.org, self.brand = UUID(t.org), UUID(t.brand)
        self.agent = OrgContext(org_id=self.org, actor_type="agent", actor_id=run_id)
        self.owner = OrgContext(
            org_id=self.org,
            actor_type="user",
            actor_id=owner_id,
            user_id=owner_id,
            role="owner",
            permissions=permissions_for("owner"),
        )

    async def propose(
        self,
        entry: dict[str, Any],
        *,
        now: datetime = WEEK_AHEAD,
        agents: registry.Registry = DELEGATED,
        **change: Any,
    ) -> CalendarChangeProposal:
        async with tenant_session(self.agent, self.test_db.app_maker) as session:
            return await svc.propose(
                session,
                self.agent,
                self.brand,
                UUID(entry["id"]),
                version=entry["version"],
                reason=change.pop("reason", "Better reach on a weekend"),
                agents=agents,
                now=now,
                **change,
            )

    async def level(self, level: int) -> None:
        async with tenant_session(self.owner, self.test_db.app_maker) as session:
            await helpers.set_level(session, self.owner, level, department="content_strategy")

    async def entry(self, entry_id: str) -> dict[str, Any]:
        return await self.t.made("viewer", "GET", f"/calendar-entries/{entry_id}", None)

    async def rows(self, path: str) -> list[dict[str, Any]]:
        r = await self.t.call("viewer", "GET", path)
        assert r.status_code == 200, r.text
        out: list[dict[str, Any]] = r.json()
        return out

    async def listed(self, query: str = "") -> list[dict[str, Any]]:
        return await self.rows(f"/calendar-proposals{query}")

    async def history(self, entry_id: str) -> list[dict[str, Any]]:
        return await self.rows(f"/calendar-entries/{entry_id}/revisions")


async def agent_run(maker: async_sessionmaker[AsyncSession], org: UUID, brand: UUID) -> UUID:
    """A finished run of the test strategist, as the agents worker records one."""
    system = OrgContext(org_id=org, actor_type="system", actor_id=None)
    async with tenant_session(system, maker) as session:
        run = AgentExecution(
            organization_id=org,
            brand_id=brand,
            agent_id=AGENT,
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
        return run.id


async def desk(client: AsyncClient, test_db: DbHandles) -> Desk:
    t = await team(client, test_db)
    run_id = await agent_run(test_db.app_maker, UUID(t.org), UUID(t.brand))
    return Desk(t, test_db, run_id, await user_id_of(client, t.subs["owner"]))


async def test_agents_propose_and_people_decide(client: AsyncClient, test_db: DbHandles) -> None:
    d = await desk(client, test_db)
    entry = (await d.t.plan()).json()

    # L1 advisory: kept as a proposal, the entry unchanged, no generic approval opened.
    advice = await d.propose(entry, changes={"topic": "Monsoon weekend in Munnar"})
    assert advice.status == "pending"
    (shown,) = await d.listed("?status=pending")
    assert shown["id"] == str(advice.id)
    assert (shown["decision"], shown["autonomy_level"]) == ("deny", 1)
    assert shown["reasons"][-1]["code"] == "advisory_only"
    assert (shown["agent_ref"], shown["kind"], shown["changes"]) == (
        f"{AGENT}@1",
        "edit",
        {"topic": "Monsoon weekend in Munnar"},
    )
    assert (shown["entry_topic"], shown["outdated"]) == ("Monsoon hill-station guide", False)
    assert (await d.entry(entry["id"]))["version"] == 1
    async with tenant_session(d.owner, test_db.app_maker) as session:
        assert await session.scalar(select(func.count()).select_from(Approval)) == 0

    # A person who can edit the calendar accepts it; the revision names them and the proposal.
    for who in ("viewer", "approver"):
        refused = await d.t.call(who, "POST", f"/calendar-proposals/{advice.id}/accept", {})
        assert refused.status_code == 403
    accepted = await d.t.made(
        "marketer", "POST", f"/calendar-proposals/{advice.id}/accept", {"note": "Good idea"}
    )
    assert (accepted["status"], accepted["note"], accepted["entry_version"]) == (
        "accepted",
        "Good idea",
        2,
    )
    marketer = await user_id_of(client, d.t.subs["marketer"])
    assert accepted["decided_by"] == str(marketer)
    entry = await d.entry(entry["id"])
    assert entry["topic"] == "Monsoon weekend in Munnar"
    history = await d.history(entry["id"])
    assert (history[-1]["actor_type"], history[-1]["user_id"], history[-1]["proposal_id"]) == (
        "user",
        str(marketer),
        str(advice.id),
    )
    assert history[-1]["reason"] == "Better reach on a weekend"
    again = await d.t.call("marketer", "POST", f"/calendar-proposals/{advice.id}/accept", {})
    assert problem(again) == (409, "proposal_accepted")

    # L5 and more than 48 hours ahead: the agent's change is made at once, in its name.
    await d.level(5)
    applied = await d.propose(entry, target="in_production")
    assert applied.status == "applied"
    entry = await d.entry(entry["id"])
    assert (entry["status"], entry["version"]) == ("in_production", 3)
    history = await d.history(entry["id"])
    assert (history[-1]["actor_type"], history[-1]["proposal_id"]) == ("agent", str(applied.id))
    assert history[-1]["agent_execution_id"] == str(d.agent.actor_id)

    # Nothing within 48 hours changes without a person, at L5 too: neither an entry that is
    # near now, nor a change that would bring an entry near.
    near = await d.propose(entry, now=DAY_BEFORE, changes={"brief": "Add a packing list"})
    sooner = await d.propose(
        entry,
        now=datetime(2027, 1, 1, tzinfo=UTC),
        changes={"planned_local": datetime(2027, 1, 2, 9, 0)},
    )
    rows = {r["id"]: r for r in await d.listed(f"?entry_id={entry['id']}&status=pending")}
    for waiting in (near, sooner):
        assert waiting.status == "pending"
        row = rows[str(waiting.id)]
        assert (row["decision"], row["reasons"][-1]["code"]) == ("needs_approval", "not_routine")
    assert rows[str(sooner.id)]["changes"] == {"planned_local": "2027-01-02T09:00:00"}
    assert (await d.entry(entry["id"]))["version"] == 3

    # A person rejects one; once the entry changes, the other can only be rejected.
    rejected = await d.t.made(
        "marketer", "POST", f"/calendar-proposals/{near.id}/reject", {"note": "Too late"}
    )
    assert (rejected["status"], rejected["note"]) == ("rejected", "Too late")
    await d.t.made(
        "marketer",
        "PATCH",
        f"/calendar-entries/{entry['id']}",
        {"version": 3, "reason": "Shorter title", "topic": "Munnar weekend"},
    )
    (stale,) = [r for r in await d.listed("?status=pending") if r["id"] == str(sooner.id)]
    assert stale["outdated"] is True
    late = await d.t.call("marketer", "POST", f"/calendar-proposals/{sooner.id}/accept", {})
    assert problem(late) == (409, "proposal_outdated")
    assert (await d.entry(entry["id"]))["planned_local"] == "2027-01-05T10:00:00"


async def test_what_agents_cannot_do(client: AsyncClient, test_db: DbHandles) -> None:
    d = await desk(client, test_db)
    entry = (await d.t.plan()).json()
    await d.level(5)

    # Without delegation the gateway refuses it, and nobody can accept a refusal.
    refused = await d.propose(entry, changes={"topic": "Anything"}, agents=strategist())
    assert refused.status == "refused"
    (row,) = await d.listed("?status=refused")
    assert row["reasons"][-1]["code"] == "not_delegated"
    accept = await d.t.call("owner", "POST", f"/calendar-proposals/{refused.id}/accept", {})
    assert problem(accept) == (409, "proposal_refused")

    # The calendar's rules apply before the gateway, and nothing is recorded for a bad change.
    with pytest.raises(ProblemError) as bad:
        await d.propose(entry, changes={"channel": "myspace"})
    assert bad.value.code == "unknown_channel"
    with pytest.raises(ProblemError) as stale:
        await d.propose({**entry, "version": 7}, target="ready")
    assert stale.value.code == "concurrent_change"
    with pytest.raises(ProblemError) as jump:
        await d.propose(entry, target="ready")
    assert jump.value.code == "invalid_transition"
    with pytest.raises(ProblemError) as same:
        await d.propose(entry, changes={"topic": entry["topic"]})
    assert same.value.code == "nothing_changes"
    with pytest.raises(ProblemError) as both:
        await d.propose(entry, changes={"topic": "x"}, target="idea")
    assert both.value.code == "validation_failed"
    assert len(await d.listed()) == 1

    # The same proposal twice is one proposal.
    first = await d.propose(entry, target="idea", agents=strategist())
    second = await d.propose(entry, target="idea", agents=strategist())
    assert first.id == second.id

    # Only agent runs propose; only people decide.
    with pytest.raises(ProblemError) as person:
        async with tenant_session(d.owner, test_db.app_maker) as session:
            await svc.propose(
                session, d.owner, d.brand, UUID(entry["id"]), version=1, reason="x", target="idea"
            )
    assert person.value.code == "agent_required"
    pending = await d.propose(entry, changes={"brief": "Add a map"}, now=DAY_BEFORE)
    with pytest.raises(ProblemError) as robot:
        async with tenant_session(d.agent, test_db.app_maker) as session:
            await svc.accept(session, d.agent, d.brand, pending.id)
    assert robot.value.code == "person_required"


async def test_proposals_stay_inside_their_organization_and_brand(
    client: AsyncClient, test_db: DbHandles
) -> None:
    d = await desk(client, test_db)
    entry = (await d.t.plan()).json()
    proposal = await d.propose(entry, changes={"topic": "Munnar"})
    other = await desk(client, test_db)
    assert await other.listed() == []
    foreign = await other.t.call(
        "marketer", "POST", f"/calendar-proposals/{proposal.id}/reject", {}
    )
    assert foreign.status_code == 404
    # Another organization's path is refused outright.
    cross = await client.get(
        f"/api/v1/orgs/{d.t.org}/brands/{d.t.brand}/calendar-proposals",
        headers=helpers.auth(other.t.subs["viewer"]),
    )
    assert cross.status_code in (403, 404)
    # And an agent run of another organization cannot propose on this entry.
    with pytest.raises(ProblemError):
        async with tenant_session(other.agent, test_db.app_maker) as session:
            await svc.propose(
                session,
                other.agent,
                d.brand,
                UUID(entry["id"]),
                version=1,
                reason="Hijack",
                changes={"topic": "x"},
                agents=DELEGATED,
            )
