"""The paid media agent's proposals (backlog 7.4.4) and the routine rule for budget changes
(7.4.3): a person asks the agent to look at the running campaigns; it reads them with its
read-only tools and proposes decisions, each checked and kept as a proposed decision; a
person approves one (asked of the Action Gateway as that person, then run like their own)
or rejects it; the agent never asks for anything. A scripted model stands in for the
agent's."""

import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import yaml
from httpx import AsyncClient
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import select

from mos.ads import proposals
from mos.ads.models import AdCampaign, AdDecision, AdReview
from mos.agent_context import ads as ad_tools
from mos.agents import registry
from mos.agents.contracts import MediaDecisionProposals, MediaReviewRequest
from mos.agents.definition import AgentDefinition
from mos.agents.tools import ToolAnswer, ToolContext
from mos.agents.validation import validate
from mos.audit.models import AuditEvent
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance import routine
from mos.governance.models import ActionRequest
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route, ToolCall, Usage
from mos.orchestration import ad_review, agent_tasks
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.types import AdReviewRequest
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_ad_budget_changes import learned
from tests.test_ad_decisions import run, running
from tests.test_ad_launch import budget, shown, system
from tests.test_calendar import Team, problem, team
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done

INPUT = re.compile(r'<input contract="paid_media.review_request@1">\n(.*)\n</input>', re.S)
NOW = datetime(2026, 12, 17, 9, tzinfo=UTC)

# --- the routine rule ------------------------------------------------------------------------


def step(hours_ago: float, previous: int, new: int) -> routine.BudgetStep:
    return routine.BudgetStep(NOW - timedelta(hours=hours_ago), previous, new)


def test_a_budget_moves_at_most_20_percent_a_day() -> None:
    ok = routine.budget_change_routine
    assert ok([], 100_000, 120_000, NOW)
    assert ok([], 100_000, 80_000, NOW)
    assert not ok([], 100_000, 120_001, NOW)
    # Earlier changes in the last 24 hours count, up and down alike, against the first base.
    assert not ok([step(3, 100_000, 110_000)], 110_000, 121_000, NOW)
    assert ok([step(3, 100_000, 110_000)], 110_000, 120_000, NOW)
    assert not ok([step(5, 100_000, 115_000)], 115_000, 100_000, NOW)
    # Older than a day: forgotten.
    assert ok([step(24, 100_000, 120_000)], 120_000, 144_000, NOW)
    assert not ok([], 0, 1, NOW)


@given(
    base=st.integers(min_value=1, max_value=10**12),
    moves=st.lists(st.integers(min_value=-(10**6), max_value=10**6), max_size=6),
)
def test_routine_changes_never_add_up_past_the_limit(base: int, moves: list[int]) -> None:
    """Whatever the sequence, the routine ones within a day never move the budget more than
    20% of where it was, in total."""
    done_: list[routine.BudgetStep] = []
    budget_now = base
    for n, move in enumerate(moves):
        new = max(1, budget_now + move)
        at = NOW + timedelta(minutes=n)
        if routine.budget_change_routine(done_, budget_now, new, at):
            done_.append(routine.BudgetStep(at, budget_now, new))
            budget_now = new
    moved = sum(abs(s.budget_minor - s.previous_minor) for s in done_)
    assert moved * 100 <= routine.BUDGET_PERCENT * base


# --- the agent's output checks ---------------------------------------------------------------

A = "01900000-0000-7000-8000-00000000aa01"
B = "01900000-0000-7000-8000-00000000aa02"


def request_with(**b: Any) -> MediaReviewRequest:
    def campaign(cid: str, **fields: Any) -> dict[str, Any]:
        return {
            "ref": f"ad_campaign:{cid}",
            "name": "Goa",
            "channel": "meta_ads",
            "objective": "OUTCOME_TRAFFIC",
            "hypothesis": "Video brings people.",
            "status": "active",
            "learning": False,
            "budget_kind": "daily",
            "budget_minor": 100_000,
            "currency": "INR",
            "first_day": "2026-12-01",
            "last_day": "2026-12-31",
            "today": "2026-12-17",
            "kpi_key": "cpc",
            "kpis": ["cpc", "ctr"],
            **fields,
        }

    return MediaReviewRequest.model_validate(
        {
            "brand_name": "Skyline",
            "campaigns": [campaign(A), campaign(B, status="paused", learning=True, **b)],
            "max_change_percent": 20,
        }
    )


def proposal(campaign: str, kind: str, **fields: Any) -> dict[str, Any]:
    return {
        "campaign_ref": f"ad_campaign:{campaign}",
        "kind": kind,
        "rationale": "Clicks got dearer every day this week.",
        "data_refs": [f"ad_campaign:{campaign}"],
        "expected_outcome": {
            "kpi_key": "cpc",
            "direction": "decrease",
            "change_percent": 10,
            "within_days": 7,
        },
        "confidence": "medium",
        **fields,
    }


def found(*items: dict[str, Any], read: frozenset[str] = frozenset()) -> list[tuple[str, ...]]:
    output = MediaDecisionProposals.model_validate({"proposals": items, "confidence": "medium"})
    return [
        (i.code, i.severity, i.path)
        for i in validate("paid_media.decision_proposals@1", output, request_with(), read=read)
    ]


def test_proposals_fit_the_campaigns_state_and_rest_on_what_was_read() -> None:
    assert found(proposal(A, "budget_change", budget_minor=110_000)) == []
    assert found(proposal(A, "budget_change", budget_minor=150_000)) == [
        ("over_change_limit", "flag", "proposals[0].budget_minor")
    ]
    assert found(proposal(A, "resume"), proposal(A, "pause")) == [
        ("duplicate_campaign", "block", "proposals[1]"),
        ("kind_not_allowed", "block", "proposals[0].kind"),
    ]
    assert found(proposal(B, "pause"), proposal(B, "budget_change")) == [
        ("duplicate_campaign", "block", "proposals[1]"),
        ("kind_not_allowed", "block", "proposals[0].kind"),
    ]
    assert found(proposal(B, "budget_change", budget_minor=110_000)) == [
        ("learning_period", "block", "proposals[0].kind")
    ]
    assert found(
        proposal(A, "budget_change"), proposal(B, "resume", budget_minor=5), read=frozenset()
    ) == [
        ("budget_missing", "block", "proposals[0].budget_minor"),
        ("budget_not_allowed", "block", "proposals[1].budget_minor"),
    ]
    assert found(proposal(A, "budget_change", budget_minor=100_000)) == [
        ("budget_unchanged", "block", "proposals[0].budget_minor")
    ]
    spend = "spend:01900000-0000-7000-8000-00000000bb01"
    cited = proposal(A, "pause", data_refs=[spend, "kpi:cpc", "kpi:roas"])
    assert found(cited) == [
        ("ref_not_read", "block", "proposals[0].data_refs[0]"),
        ("ref_not_read", "block", "proposals[0].data_refs[2]"),
    ]
    assert found(cited, read=frozenset({spend})) == [
        ("ref_not_read", "block", "proposals[0].data_refs[2]")
    ]
    roas = proposal(A, "pause") | {
        "expected_outcome": {
            "kpi_key": "roas",
            "direction": "at_least",
            "target": "3",
            "within_days": 7,
        }
    }
    assert found(roas) == [("kpi_not_measurable", "block", "proposals[0].expected_outcome.kpi_key")]
    unknown = proposal("01900000-0000-7000-8000-00000000aa09", "pause")
    assert found(unknown) == [("unknown_campaign", "block", "proposals[0]")]


def test_the_agent_is_a_read_only_draft_with_an_eval_set() -> None:
    from mos.agents import evaluation

    definition = registry.registry().get(proposals.AGENT, 1)
    assert definition is not None
    # A draft until its live evaluation passes (no eval_results.json record yet).
    assert (definition.status, definition.department) == ("draft", "paid_media")
    assert definition.actions_prohibited == ("*",)
    assert definition.actions_requested == ()
    assert set(definition.tools_allowed) == {
        "ads.campaigns.read",
        "ads.spend.read",
        "ads.kpi.read",
        "ads.decisions.read",
        "budgets.read",
        "kpis.read",
    }
    assert registry.registry().get(proposals.AGENT) is None
    cases = evaluation.eval_sets()[proposals.AGENT].cases
    assert len(cases) >= evaluation.MIN_CASES
    assert any("adversarial" in c.tags for c in cases)
    for case in cases:
        MediaReviewRequest.model_validate(case.input)


# --- asking, proposing, deciding -------------------------------------------------------------


class Buyer:
    """Reads the campaigns and their decisions, then proposes for each campaign it is given:
    a budget 10% higher for the first, a pause for the second; it cites only what it was
    given or read."""

    name = "scripted"

    def __init__(self, raise_by: int = 10) -> None:
        self.raise_by = raise_by
        self.given: list[dict[str, Any]] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        given = json.loads(match[1])
        first = given["campaigns"][0]
        if len(request.messages) == 1:
            self.given.append(given)
            cid = first["ref"].removeprefix("ad_campaign:")
            calls = (
                ToolCall("t1", "ads_campaigns_read", {}),
                ToolCall("t2", "ads_decisions_read", {"campaign_id": cid}),
                ToolCall("t3", "budgets_read", {}),
            )
            return Completion("", "tool_use", Usage(500, 20), "m", tool_calls=calls)
        out = []
        for n, c in enumerate(given["campaigns"][:2]):
            body: dict[str, Any] = {"kind": "pause"}
            if n == 0:
                new = c["budget_minor"] * (100 + self.raise_by) // 100
                body = {"kind": "budget_change", "budget_minor": new}
            out.append(
                {
                    "campaign_ref": c["ref"],
                    **body,
                    "rationale": "Clicks cost less than the campaign's target this week.",
                    "data_refs": [c["ref"], f"kpi:{c['kpi_key']}"],
                    "expected_outcome": {
                        "kpi_key": "cpc",
                        "direction": "at_most",
                        "target": "30.00",
                        "within_days": 7,
                    },
                    "confidence": "low",
                }
            )
        return done(json.dumps({"proposals": out, "gaps": ["Few days."], "confidence": "low"}))


def buyers(*, active: bool = True) -> list[AgentDefinition]:
    source = registry.DEFINITIONS_DIR / "paid_media" / "d8.media_buyer.v1.yaml"
    base = yaml.safe_load(source.read_text())
    return [AgentDefinition.model_validate({**base, "status": "active" if active else "draft"})]


@pytest.fixture
def active_buyer(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real definitions, with the paid media agent active."""
    real = [d for d in registry.registry().versions() if d.id != proposals.AGENT]
    agents = registry.Registry(real + buyers())
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def services(provider: Buyer) -> AgentServices:
    gateway = Gateway({"anthropic": provider, "backup": provider}, ROUTES, BACKUP_PRICES)
    return AgentServices(gateway, LocalHashingEmbedder())


async def answered(
    t: Team, test_db: DbHandles, review_id: str, provider: Buyer
) -> tuple[str, str | None]:
    """The workflow's steps, without Temporal."""
    ctx = system(t)
    request = AdReviewRequest(org_id=UUID(t.org), review_id=UUID(review_id))
    async with tenant_session(ctx, test_db.app_maker) as session:
        step_ = await ad_review.prepare(session, ctx, request, f"test/{uuid4()}")
    if step_.next == "done":
        return step_.status, step_.reason
    assert step_.task_id is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert await agent_tasks.claim(session, ctx, step_.task_id) == "in_progress"
    async with tenant_session(ctx, test_db.app_maker) as session:
        ran = await agent_tasks.run(
            session, ctx, services(provider), step_.task_id, final_attempt=True
        )
        assert ran.execution is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        step_ = await ad_review.record(session, ctx, request, step_.task_id)
    return step_.status, step_.reason


async def two_running(
    t: Team, test_db: DbHandles, store: S3ObjectStore
) -> tuple[dict[str, Any], dict[str, Any]]:
    await budget(t, test_db)
    _, a = await running(t, test_db, store)
    _, b = await running(t, test_db, store)
    return await learned(t, test_db, a), b


async def asked(t: Team, who: str = "marketer", body: Any = None) -> Any:
    return await t.call(who, "POST", "/ad-reviews", body if body is not None else {})


@pytest.mark.integration
@pytest.mark.usefixtures("active_buyer")
async def test_proposals_wait_for_a_person_and_an_approved_one_runs_as_that_person(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    a, b = await two_running(t, test_db, s3_store)
    assert problem(await asked(t, "viewer")) == (403, "forbidden")
    r = await asked(t, body={"campaign_ids": [a["id"], b["id"]]})
    assert r.status_code == 202, r.text
    review = r.json()
    assert (review["status"], review["campaigns"], review["proposals"]) == ("requested", 2, [])
    assert problem(await asked(t)) == (409, "too_many_requests")

    buyer = Buyer()
    assert await answered(t, test_db, review["id"], buyer) == ("answered", None)
    [given] = buyer.given
    assert [c["ref"] for c in given["campaigns"]] == [
        f"ad_campaign:{a['id']}",
        f"ad_campaign:{b['id']}",
    ]
    assert (given["max_change_percent"], given["campaigns"][1]["learning"]) == (20, True)
    out = await t.made("viewer", "GET", f"/ad-reviews/{review['id']}", None)
    assert (out["status"], out["confidence"], out["gaps"]) == ("answered", "low", ["Few days."])
    raise_, pause = out["proposals"]
    assert (raise_["kind"], raise_["status"], raise_["proposed_by_type"]) == (
        "budget_change",
        "proposed",
        "agent",
    )
    assert raise_["proposed_by_ref"] == "d8.media_buyer@1"
    assert raise_["change"] == {
        "budget_kind": "daily",
        "previous_minor": 200_000,
        "budget_minor": 220_000,
    }
    assert raise_["agent_notes"] == {
        "confidence": "low",
        "warnings": [],
        "campaign_version": a["version"],
    }
    assert (pause["kind"], pause["ad_campaign_id"]) == ("pause", b["id"])
    # Nothing was asked of the gateway: the agent never asks.
    async with tenant_session(system(t), test_db.app_maker) as session:
        agents_asked = await session.scalars(
            select(ActionRequest).where(ActionRequest.requester_type == "agent")
        )
        assert list(agents_asked) == []

    path = f"/ad-decisions/{raise_['id']}"
    assert problem(
        await t.call("viewer", "POST", f"{path}/approve", {"version": a["version"]})
    ) == (
        403,
        "forbidden",
    )
    stale = await t.call("marketer", "POST", f"{path}/approve", {"version": a["version"] + 1})
    assert problem(stale) == (409, "version_conflict")
    ok = await t.call("marketer", "POST", f"{path}/approve", {"version": a["version"]})
    assert ok.status_code == 200, ok.text
    approved = ok.json()
    assert (approved["status"], approved["requests"], approved["proposed_by_type"]) == (
        "requested",
        1,
        "agent",
    )
    assert approved["requested_by"] == approved["agent_notes"]["decided_by"]
    again = await t.call("marketer", "POST", f"{path}/approve", {"version": a["version"]})
    assert problem(again) == (409, "already_decided")
    async with tenant_session(system(t), test_db.app_maker) as session:
        req = await session.get(ActionRequest, UUID(approved["action_request_id"]))
        assert req is not None
        assert (req.action_type, req.requester_type) == ("ads.budget_change", "user")
        assert str(req.requester_ref) == approved["requested_by"]
        decided = await session.scalar(
            select(AuditEvent)
            .where(AuditEvent.action == "governance.action.decided", AuditEvent.entity_id == req.id)
            .order_by(AuditEvent.seq.desc())
        )
        assert decided is not None
        assert decided.data["routine"] is True
    assert await run(t, test_db, s3_store, approved) == "executed"
    assert (await shown(t, a))["budget_minor"] == 220_000

    note = {"note": "Not before the sale ends."}
    rejected = await t.made("marketer", "POST", f"/ad-decisions/{pause['id']}/reject", note)
    assert (rejected["status"], rejected["reason"]) == (
        "rejected",
        "Rejected by a person: Not before the sale ends.",
    )
    assert (await shown(t, b))["status"] == "active"
    # A person's own decision is not approved here.
    async with tenant_session(system(t), test_db.app_maker) as session:
        launch_ = await session.scalar(
            select(AdDecision).where(
                AdDecision.ad_campaign_id == UUID(a["id"]), AdDecision.kind == "launch"
            )
        )
        assert launch_ is not None
    own = await t.call("marketer", "POST", f"/ad-decisions/{launch_.id}/reject", {})
    assert problem(own) == (409, "not_a_proposal")


@pytest.mark.integration
@pytest.mark.usefixtures("active_buyer")
async def test_a_large_raise_is_flagged_not_routine_and_stale_proposals_are_refused(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    a, _b = await two_running(t, test_db, s3_store)
    review = (await asked(t, body={"campaign_ids": [a["id"]]})).json()
    assert await answered(t, test_db, review["id"], Buyer(raise_by=25)) == ("answered", None)
    [raise_] = (await t.made("viewer", "GET", f"/ad-reviews/{review['id']}", None))["proposals"]
    assert raise_["agent_notes"]["warnings"] == ["over_change_limit: 25% > 20%"]
    ok = await t.made(
        "marketer", "POST", f"/ad-decisions/{raise_['id']}/approve", {"version": a["version"]}
    )
    async with tenant_session(system(t), test_db.app_maker) as session:
        decided = await session.scalar(
            select(AuditEvent)
            .where(
                AuditEvent.action == "governance.action.decided",
                AuditEvent.entity_id == UUID(ok["action_request_id"]),
            )
            .order_by(AuditEvent.seq.desc())
        )
        assert decided is not None
        assert decided.data["routine"] is False
    assert await run(t, test_db, s3_store, ok) == "executed"

    # The campaign changed since the agent's next proposal: it is refused, not run.
    review = (await asked(t, body={"campaign_ids": [a["id"]]})).json()
    assert await answered(t, test_db, review["id"], Buyer(raise_by=5)) == ("answered", None)
    [later] = (await t.made("viewer", "GET", f"/ad-reviews/{review['id']}", None))["proposals"]
    now = await shown(t, a)
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(AdCampaign, UUID(a["id"]))
        assert row is not None
        row.version += 1
    late = await t.call(
        "marketer", "POST", f"/ad-decisions/{later['id']}/approve", {"version": now["version"] + 1}
    )
    assert problem(late) == (409, "proposal_outdated")


@pytest.mark.integration
@pytest.mark.usefixtures("active_buyer")
async def test_a_proposal_the_campaign_no_longer_allows_is_dropped_and_newer_ones_replace(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    a, b = await two_running(t, test_db, s3_store)
    first = (await asked(t, body={"campaign_ids": [b["id"], a["id"]]})).json()
    # The first campaign it is given is still learning: a budget change for it is blocked by
    # the agent's checks, so the whole answer is refused and the review fails.
    status, reason = await answered(t, test_db, first["id"], Buyer())
    assert status == "failed"
    assert reason is not None
    assert reason.startswith("The paid media agent could not answer.")

    review = (await asked(t, body={"campaign_ids": [a["id"], b["id"]]})).json()
    # The second campaign is paused by a person before the agent's answer is recorded.
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(AdCampaign, UUID(b["id"]))
        assert row is not None
        row.status = "paused"
    assert await answered(t, test_db, review["id"], Buyer()) == ("answered", None)
    out = await t.made("viewer", "GET", f"/ad-reviews/{review['id']}", None)
    assert [p["kind"] for p in out["proposals"]] == ["budget_change"]
    [dropped] = out["dropped"]
    assert (dropped["kind"], dropped["campaign_ref"]) == ("pause", f"ad_campaign:{b['id']}")
    assert dropped["issues"][0].startswith("not_active")

    again = (await asked(t, body={"campaign_ids": [a["id"]]})).json()
    assert await answered(t, test_db, again["id"], Buyer(raise_by=15)) == ("answered", None)
    older = await t.made("viewer", "GET", f"/ad-decisions/{out['proposals'][0]['id']}", None)
    assert (older["status"], older["reason"]) == (
        "withdrawn",
        "A newer proposal from the paid media agent replaced it.",
    )


@pytest.mark.integration
async def test_without_an_active_agent_or_running_campaigns_nothing_is_proposed(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    assert problem(await asked(t)) == (422, "nothing_running")
    await budget(t, test_db)
    _, c = await running(t, test_db, s3_store)
    unknown = {"campaign_ids": [str(uuid4())]}
    assert problem(await asked(t, body=unknown)) == (422, "campaign_not_running")
    review = (await asked(t)).json()
    # The agent is a draft until its live evaluation passes.
    status, reason = await answered(t, test_db, review["id"], Buyer())
    assert (status, reason) == ("failed", ad_review.NO_AGENT)
    listed = (await t.call("viewer", "GET", f"/ad-campaigns/{c['id']}/decisions")).json()
    assert [d["kind"] for d in listed] == ["launch"]


@pytest.mark.integration
async def test_other_organizations_see_no_reviews_or_proposals(
    t: Team, client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    _, c = await running(t, test_db, s3_store)
    review = (await asked(t)).json()
    other = await team(client, test_db)
    assert problem(await other.call("viewer", "GET", f"/ad-reviews/{review['id']}")) == (
        404,
        "not_found",
    )
    listed = await other.call("viewer", "GET", "/ad-reviews")
    assert (listed.status_code, listed.json()) == (200, [])
    async with tenant_session(system(other), test_db.app_maker) as session:
        assert await session.get(AdReview, UUID(review["id"])) is None
    async with tenant_session(system(t), test_db.app_maker) as session:
        launch_ = await session.scalar(
            select(AdDecision).where(AdDecision.ad_campaign_id == UUID(c["id"]))
        )
        assert launch_ is not None
    approve = await other.call(
        "marketer", "POST", f"/ad-decisions/{launch_.id}/approve", {"version": 1}
    )
    assert problem(approve) == (404, "not_found")


@pytest.mark.integration
async def test_the_tools_read_only_the_brands_campaigns(
    t: Team, client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    _, c = await running(t, test_db, s3_store)
    tools = ad_tools.tools()
    ctx = system(t)
    async with tenant_session(ctx, test_db.app_maker) as session:
        tc = ToolContext(session, ctx, UUID(t.brand))
        listed = await tools["ads.campaigns.read"].handler(tc, ad_tools.NoArgs())
        assert isinstance(listed, ToolAnswer)
        assert listed.refs == (f"ad_campaign:{c['id']}",)
        args = ad_tools.CampaignArgs(campaign_id=UUID(c["id"]))
        decided = await tools["ads.decisions.read"].handler(tc, args)
        assert isinstance(decided, ToolAnswer)
        assert '"kind": "launch"' in decided.text
        spend = await tools["ads.spend.read"].handler(tc, args)
        assert isinstance(spend, str)
        assert "missing, not zero" in spend
        kpi = ad_tools.KpiArgs(campaign_id=UUID(c["id"]), kpi_key="roas")
        assert "only these KPIs" in str(await tools["ads.kpi.read"].handler(tc, kpi))
        kpi = ad_tools.KpiArgs(campaign_id=UUID(c["id"]), kpi_key="cpc")
        early = str(await tools["ads.kpi.read"].handler(tc, kpi))
        assert "no complete day" in early or "no numbers yet" in early
        budgets = await tools["budgets.read"].handler(tc, ad_tools.NoArgs())
        assert '"limit_minor": 10000000' in str(budgets)
    other = await team(client, test_db)
    octx = system(other)
    async with tenant_session(octx, test_db.app_maker) as session:
        tc = ToolContext(session, octx, UUID(other.brand))
        assert await tools["ads.spend.read"].handler(tc, args) == ad_tools.NO_CAMPAIGN
        assert await tools["ads.campaigns.read"].handler(tc, ad_tools.NoArgs()) == ad_tools.NOTHING
