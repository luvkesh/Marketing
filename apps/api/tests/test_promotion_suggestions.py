"""Promotion suggestions (backlog 8.4.3, AUTONOMY_POLICY.md §6): the 30-day figures per
department and channel computed in code, judged against the thresholds, shown to owners
and never applied."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text, update

from mos.agents.models import AgentExecution
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.creative import master
from mos.governance import approvals, policy, policy_store
from mos.governance.gateway import Requester
from mos.governance.models import ActionExecution, AutonomySetting
from mos.measurement.values import MetricValue
from mos.promotion import service as promotion
from mos.tenancy.models import Organization
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, qa_team_reads, set_level, user_id_of
from tests.test_api_governance import Delegated, Org, publish, submit
from tests.test_calendar import team
from tests.test_connector_sync import make_org
from tests.test_master_content import approved_brief, move, written

TOUCHED = ("autonomy_setting", "autonomy_demotion", "audit_event", "outbox_event")
PERIOD = (date(2026, 11, 17), date(2026, 12, 16))


def good(**changed: MetricValue) -> dict[str, MetricValue]:
    figures = {
        "override_rate": promotion.rate("override_rate", 1, 50, PERIOD, "-"),
        "qa_first_pass_rate": promotion.rate("qa_first_pass_rate", 17, 20, PERIOD, "-"),
        "policy_incidents": promotion.count("policy_incidents", 0, PERIOD),
        "publishing_success_rate": promotion.rate("publishing_success_rate", 99, 100, PERIOD, "-"),
    }
    return figures | changed


def test_rates_are_exact_and_nothing_to_divide_by_is_unavailable() -> None:
    r = promotion.rate("override_rate", 1, 3, PERIOD, "none decided")
    assert (r.value, r.unit, r.classification, r.rows) == ("33.33", "percent", "calculated", 3)
    assert r.inputs == {"part": "1", "whole": "3"}
    missing = promotion.rate("override_rate", 0, 0, PERIOD, "none decided")
    assert (missing.status, missing.value, missing.reason) == ("unavailable", None, "none decided")
    # The registry KPIs are calculated by the measurement engine with their own inputs.
    qa = promotion.rate("qa_first_pass_rate", 17, 20, PERIOD, "-")
    assert (qa.kpi, qa.value, qa.classification, qa.period) == (
        "qa_first_pass_rate",
        "85.00",
        "calculated",
        PERIOD,
    )
    assert qa.inputs == {"first_review_approved": "17", "initially_reviewed": "20"}
    pub = promotion.rate("publishing_success_rate", 0, 0, PERIOD, "nothing finished")
    assert (pub.status, pub.reason, pub.inputs["attempted_publications"]) == (
        "unavailable",
        "nothing finished",
        "0",
    )


def test_eligible_only_when_every_criterion_holds() -> None:
    criteria, eligible, reasons = promotion.judge(3, 30, good())
    assert eligible
    assert reasons == []
    assert [(c.key, c.status) for c in criteria] == [
        ("days_at_level", "met"),
        ("override_rate", "met"),
        ("qa_first_pass_rate", "met"),
        ("policy_incidents", "met"),
        ("publishing_success_rate", "met"),
    ]
    # Each threshold is a bound: 4.99% override, 85% QA and 99% publishing pass ...
    edge = good(
        override_rate=promotion.rate("override_rate", 499, 10000, PERIOD, "-"),
        qa_first_pass_rate=promotion.rate("qa_first_pass_rate", 85, 100, PERIOD, "-"),
        publishing_success_rate=promotion.rate("publishing_success_rate", 99, 100, PERIOD, "-"),
    )
    assert promotion.judge(3, 30, edge)[1]
    # ... and 5% override, 84.99% QA and 98.99% publishing fail.
    over = good(
        override_rate=promotion.rate("override_rate", 1, 20, PERIOD, "-"),
        qa_first_pass_rate=promotion.rate("qa_first_pass_rate", 8499, 10000, PERIOD, "-"),
        publishing_success_rate=promotion.rate("publishing_success_rate", 9899, 10000, PERIOD, "-"),
    )
    criteria, eligible, reasons = promotion.judge(3, 30, over)
    assert not eligible
    assert reasons == [
        "override_rate: 5.00, needs < 5%",
        "qa_first_pass_rate: 84.99, needs >= 85%",
        "publishing_success_rate: 98.99, needs >= 99%",
    ]
    assert {c.key: c.status for c in criteria}["override_rate"] == "not_met"
    # 29 days at the level is one short; one incident is too many.
    _, eligible, reasons = promotion.judge(3, 29, good())
    assert (eligible, reasons) == (False, ["days_at_level: 29 of 30"])
    assert not promotion.judge(3, 30, good(policy_incidents=promotion.count("p", 1, PERIOD)))[1]
    _, eligible, reasons = promotion.judge(5, 90, good())
    assert (eligible, reasons) == (False, ["already at the highest level"])


def test_missing_figures_are_unavailable_and_never_pass() -> None:
    for key in promotion.FIGURES:
        none = promotion.rate(key, 0, 0, PERIOD, "nothing here")
        criteria, eligible, reasons = promotion.judge(3, 30, good(**{key: none}))
        assert not eligible
        assert {c.key: c.status for c in criteria}[key] == "unavailable"
        assert reasons == [f"{key}: unavailable (nothing here)"]
    # A figure left out altogether is unavailable too.
    figures = good()
    del figures["publishing_success_rate"]
    criteria, eligible, reasons = promotion.judge(3, 30, figures)
    assert not eligible
    assert reasons == ["publishing_success_rate: unavailable (no figure)"]


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.mark.integration
async def test_the_suggestion_names_its_figures_and_never_changes_a_level(
    client: AsyncClient, test_db: DbHandles
) -> None:
    org = await make_org(client)
    rules = policy.RuleSet(
        rules=(
            policy.Rule.model_validate(
                {
                    "id": "no-goa",
                    "description": "No Goa posts",
                    "when": {"kind": "contains_terms", "terms": ["Goa"]},
                    "effect": "deny",
                }
            ),
        )
    )
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        await set_level(session, org.ctx(), 3, department="organic_social")
        await policy_store.save(session, org.ctx(), rules)
    agent = Requester("agent", "d6.channel_specialist@1")
    ports: dict[str, Any] = {"delegations": Delegated("content.publish")}
    asked = []
    for n in range(3):
        body = publish(org, f"post-{n}", payload={"text": f"Jaipur in winter {n}"})
        asked.append(await submit(test_db, org, body, agent, **ports))
    await submit(test_db, org, publish(org, "goa"), agent, **ports)  # a policy incident
    reviewer, reviewer_id = await add_member(test_db, org.org_id, org.owner_id, "owner")
    ctx = Org(reviewer, org.org_id, org.brand_id, reviewer_id).ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        for n, done in enumerate(asked):
            found = await approvals.for_request(session, done.request.id)
            assert found is not None
            await approvals.decide(
                session, ctx, found.id, approve=n > 0, comment="Not this week" if n == 0 else None
            )

        # The two approved posts ran: one verified, one failed at the platform.
        for done, ok in ((asked[1], True), (asked[2], False)):
            session.add(
                ActionExecution(
                    organization_id=org.org_id,
                    action_request_id=done.request.id,
                    status="succeeded" if ok else "failed",
                    verified=True if ok else None,
                    error=None if ok else "refused",
                    started_by_type="system",
                    finished_at=datetime.now(UTC),
                )
            )

    path = f"{org.base}/governance/autonomy/promotion-suggestions?brand_id={org.brand_id}"
    r = await client.get(path, headers=auth(org.owner))
    assert r.status_code == 200, r.text
    [s] = r.json()
    assert (s["department"], s["channel"]) == ("organic_social", "instagram")
    # The demotion from the incident lowered content.publish there; the lowest level shows.
    assert s["level"] == 2
    figures = s["figures"]
    assert set(figures) == set(promotion.FIGURES)
    assert Decimal(figures["override_rate"]["value"]) == Decimal("33.33")
    assert figures["override_rate"]["inputs"] == {"part": "1", "whole": "3"}
    assert figures["policy_incidents"]["value"] == "1"
    assert figures["publishing_success_rate"]["value"] == "50.00"
    assert figures["qa_first_pass_rate"]["status"] == "unavailable"
    assert s["eligible"] is False
    assert s["suggested_level"] is None
    assert any(x.startswith("override_rate: 33.33") for x in s["reasons"])
    status = {c["key"]: c["status"] for c in s["criteria"]}
    assert (status["policy_incidents"], status["qa_first_pass_rate"]) == ("not_met", "unavailable")
    assert (
        "qa_first_pass_rate: unavailable (nothing on this channel had its first QA review"
        " in the last 30 days)"
    ) in s["reasons"]

    # Nothing is written: no setting, demotion, audit or event row, before or after.
    async def written() -> list[int]:
        async with test_db.owner_engine.connect() as conn:
            return [
                int(
                    await conn.scalar(
                        text(f"SELECT count(*) FROM {table} WHERE organization_id = :o"),  # noqa: S608
                        {"o": org.org_id},
                    )
                    or 0
                )
                for table in TOUCHED
            ]

    before = await written()
    for _ in range(2):
        assert (await client.get(path, headers=auth(org.owner))).status_code == 200
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        await promotion.suggestions(session, org.org_id, org.brand_id)
    assert await written() == before
    levels = s["level"]
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        [still] = await promotion.suggestions(session, org.org_id, org.brand_id)
    assert still.level == levels

    # Days at the level count from the newest setting that applies there.
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            update(AutonomySetting)
            .where(AutonomySetting.organization_id == org.org_id)
            .values(created_at=datetime.now(UTC) - timedelta(days=40))
        )
        await conn.execute(
            update(Organization)
            .where(Organization.id == org.org_id)
            .values(created_at=datetime.now(UTC) - timedelta(days=90))
        )
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        [again] = await promotion.suggestions(session, org.org_id, org.brand_id)
    assert again.days_at_level == 40

    # Whoever reads the autonomy settings reads the suggestions; a member limited to other
    # brands, another organization and an unknown brand do not.
    viewer, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer")
    assert (await client.get(path, headers=auth(viewer))).status_code == 200
    limited, _ = await add_member(test_db, org.org_id, org.owner_id, "marketer", [uuid7()])
    assert (await client.get(path, headers=auth(limited))).status_code == 404
    unknown = f"{org.base}/governance/autonomy/promotion-suggestions?brand_id={uuid7()}"
    assert (await client.get(unknown, headers=auth(org.owner))).status_code == 404
    other = await make_org(client)
    there = f"{other.base}/governance/autonomy/promotion-suggestions?brand_id={org.brand_id}"
    assert (await client.get(there, headers=auth(other.owner))).status_code == 404
    async with tenant_session(other.ctx(), test_db.app_maker) as session:
        # Row-level security: org A's records are invisible from B even by A's brand id.
        assert await promotion.suggestions(session, other.org_id, org.brand_id) == []


async def _run(test_db: DbHandles, org: UUID, brand: UUID) -> UUID:
    async with tenant_session(OrgContext(org, "system", None), test_db.app_maker) as s:
        run = AgentExecution(
            organization_id=org,
            brand_id=brand,
            agent_id="d4.copywriter",
            agent_version=1,
            definition_hash="0" * 64,
            runtime_template="llm_tool_loop",
            runtime_version=1,
            input_contract="creative.copy_request@1",
            output_contract="creative.master_copy@1",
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
        s.add(run)
        await s.flush()
        return run.id


@pytest.mark.integration
async def test_agent_content_a_person_changed_or_rejected_is_an_override(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    org, brand = UUID(t.org), UUID(t.brand)
    agent = OrgContext(org, "agent", await _run(test_db, org, brand))

    async def draft(brief: dict[str, Any]) -> dict[str, Any]:
        async with tenant_session(agent, test_db.app_maker) as s:
            made = await master.create(
                s,
                agent,
                brand,
                UUID(brief["id"]),
                master.Content(concept="c", headline="h", core_message="m", body="b"),
            )
            made_id = made.id
        r = await t.call("viewer", "GET", f"/master-content/{made_id}")
        out: dict[str, Any] = r.json()
        return out

    changed, rejected, kept, still_open = [await approved_brief(t) for _ in range(4)]
    # A person rewrote the agent's draft: overridden.
    first = await draft(changed)
    await written(t, changed, based_on_id=first["id"])
    # A person rejected one: overridden.
    second = await draft(rejected)
    assert (await move(t, "marketer", second, "in_qa")).status_code == 200
    r = await move(t, "approver", second, "rejected", "Off brand")
    assert r.status_code == 200, r.text
    # A person approved one as it was: counted, not overridden.
    third = await draft(kept)
    assert (await move(t, "marketer", third, "in_qa")).status_code == 200
    # Its production workflow has the QA team read it; here a person asks for that.
    asker = await user_id_of(client, t.subs["marketer"])
    asked = (brand, asker, "master_content")
    await qa_team_reads(test_db.app_maker, org, UUID(third["id"]), asked=asked)
    r = await move(t, "approver", third, "approved")
    assert r.status_code == 200, r.text
    # Still open: not counted yet.
    await draft(still_open)

    async with tenant_session(OrgContext(org, "system", None), test_db.app_maker) as session:
        found = await promotion.suggestions(session, org, brand)
    [s] = [x for x in found if (x.department, x.channel) == ("creative_production", None)]
    override = s.figures["override_rate"]
    assert (override.value, override.inputs) == ("66.67", {"part": "2", "whole": "3"})
    assert not s.eligible
