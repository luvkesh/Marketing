"""Promotion suggestions (backlog 8.4.3, AUTONOMY_POLICY.md §6): the 30-day figures per
department and channel computed in code, judged against the thresholds, shown to owners
and never applied."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from mos.core.db import tenant_session
from mos.governance import approvals, policy, policy_store
from mos.governance.gateway import Requester
from mos.governance.models import ActionExecution, AutonomySetting
from mos.measurement.values import MetricValue
from mos.promotion import service as promotion
from mos.tenancy.models import Organization
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, set_level
from tests.test_api_governance import Delegated, Org, publish, submit
from tests.test_connector_sync import make_org

PERIOD = (date(2026, 11, 17), date(2026, 12, 16))


def good(**changed: MetricValue) -> dict[str, MetricValue]:
    figures = {
        "override_rate": promotion.rate("override_rate", 1, 50, PERIOD, "-"),
        "qa_first_pass": promotion.rate("qa_first_pass", 17, 20, PERIOD, "-"),
        "policy_incidents": promotion.count("policy_incidents", 0, PERIOD),
        "publishing_success": promotion.rate("publishing_success", 100, 100, PERIOD, "-"),
    }
    return figures | changed


def test_rates_are_exact_and_nothing_to_divide_by_is_unavailable() -> None:
    r = promotion.rate("override_rate", 1, 3, PERIOD, "none decided")
    assert (r.value, r.unit, r.classification, r.rows) == ("33.33", "percent", "calculated", 3)
    assert r.inputs == {"part": "1", "whole": "3"}
    missing = promotion.rate("override_rate", 0, 0, PERIOD, "none decided")
    assert (missing.status, missing.value, missing.reason) == ("unavailable", None, "none decided")


def test_eligible_only_when_every_criterion_holds() -> None:
    criteria, eligible, reasons = promotion.judge(3, 30, good())
    assert eligible
    assert reasons == []
    assert [c.key for c in criteria] == [
        "days_at_level",
        "override_rate",
        "qa_first_pass",
        "policy_incidents",
        "publishing_success",
    ]
    # Each threshold is a bound: 5% override and 98.99% publishing fail, 85% QA passes.
    edge = good(
        override_rate=promotion.rate("override_rate", 1, 20, PERIOD, "-"),
        qa_first_pass=promotion.rate("qa_first_pass", 85, 100, PERIOD, "-"),
        publishing_success=promotion.rate("publishing_success", 9899, 10000, PERIOD, "-"),
    )
    _, eligible, reasons = promotion.judge(3, 30, edge)
    assert not eligible
    assert reasons == ["override_rate: 5.00, needs < 5%", "publishing_success: 98.99, needs >= 99%"]
    assert not promotion.judge(3, 29, good())[1]
    assert not promotion.judge(3, 30, good(policy_incidents=promotion.count("p", 1, PERIOD)))[1]
    _, eligible, reasons = promotion.judge(5, 90, good())
    assert (eligible, reasons) == (False, ["already at the highest level"])
    # Missing is never good enough.
    none = promotion.rate("qa_first_pass", 0, 0, PERIOD, "no QA reviews")
    _, eligible, reasons = promotion.judge(3, 30, good(qa_first_pass=none))
    assert (eligible, reasons) == (False, ["qa_first_pass: no QA reviews"])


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
    assert set(figures) == {
        "override_rate",
        "qa_first_pass",
        "policy_incidents",
        "publishing_success",
    }
    assert Decimal(figures["override_rate"]["value"]) == Decimal("33.33")
    assert figures["override_rate"]["inputs"] == {"part": "1", "whole": "3"}
    assert figures["policy_incidents"]["value"] == "1"
    assert figures["publishing_success"]["value"] == "50.00"
    assert figures["qa_first_pass"]["status"] == "unavailable"
    assert s["eligible"] is False
    assert s["suggested_level"] is None
    assert any(x.startswith("override_rate: 33.33") for x in s["reasons"])
    assert {c["key"]: c["met"] for c in s["criteria"]}["policy_incidents"] is False

    # Nothing changed: reading suggestions writes no setting.
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        before = len(list(await session.scalars(select(AutonomySetting))))
        await promotion.suggestions(session, org.org_id, org.brand_id)
        assert len(list(await session.scalars(select(AutonomySetting)))) == before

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

    # Owners see it; a viewer, another organization and another brand's member do not.
    viewer, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer")
    assert (await client.get(path, headers=auth(viewer))).status_code == 403
    other = await make_org(client)
    there = f"{other.base}/governance/autonomy/promotion-suggestions?brand_id={org.brand_id}"
    assert (await client.get(there, headers=auth(other.owner))).status_code == 404
