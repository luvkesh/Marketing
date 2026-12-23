"""Experiments (backlog 8.1.2; AC: a running experiment's design cannot change (409); the
gateway decides every start). The sample each arm needs is the statistics module's, the
start is an ``experiment.start`` request of the Action Gateway, and the design is locked
with a hash in the service and in the database."""

from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import S3ObjectStore
from mos.experiments import design, service
from mos.governance.catalog import ACTION_TYPES
from mos.governance.models import ActionRequest, Approval
from mos.measurement import stats
from mos.measurement.registry import registry
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, team
from tests.test_publications import approved_adaptation

# --- the design, as pure code -------------------------------------------------------------


def inputs(**over: Any) -> design.Inputs:
    base: dict[str, Any] = {
        "baseline": Decimal(5),
        "baseline_sd": None,
        "minimum_detectable_effect": Decimal(1),
        "alpha": Decimal("0.05"),
        "power": Decimal("0.8"),
        "arms": 2,
        "stopping_rule": "fixed_horizon",
        "interim_looks": None,
    }
    return design.Inputs(**{**base, **over})


def kpi(key: str) -> Any:
    found = registry().get(key)
    assert found is not None
    return found


def test_a_share_kpi_is_two_proportions_and_any_other_a_mean_per_post() -> None:
    assert design.comparison_of(kpi("ctr")) == design.Comparison(
        "two_proportions", "impressions", "clicks", "impressions"
    )
    assert design.comparison_of(kpi("er_reach")).trials == "reach"
    assert design.comparison_of(kpi("engaged_sessions")) == design.Comparison("two_means", "post")
    # A ratio of money is not a share of trials.
    assert design.comparison_of(kpi("cpc")).test == "two_means"


def test_the_sample_size_is_the_statistics_modules() -> None:
    planned = design.plan(kpi("ctr"), inputs())
    expected = stats.sample_size_two_proportions(0.05, 0.06, alpha=0.05, power=0.8)
    assert (planned.required_per_arm, planned.method) == (expected.per_arm, expected.method)
    assert planned.exact_per_arm == expected.exact_per_arm
    # Three arms: two comparisons with the control, each at alpha / 2.
    three = design.plan(kpi("ctr"), inputs(arms=3))
    wider = stats.sample_size_two_proportions(0.05, 0.06, alpha=0.025, power=0.8)
    assert (three.comparisons, three.required_per_arm) == (2, wider.per_arm)
    # Lower is better: the effect moves the rate down.
    bounce = design.plan(kpi("email_bounce_rate"), inputs())
    down = stats.sample_size_two_proportions(0.05, 0.04, alpha=0.05, power=0.8)
    assert bounce.required_per_arm == down.per_arm
    means = design.plan(
        kpi("engaged_sessions"),
        inputs(baseline=Decimal(120), baseline_sd=Decimal(40), minimum_detectable_effect=10),
    )
    assert means.required_per_arm == stats.sample_size_two_means(10, 40).per_arm


def test_obrien_fleming_looks_are_the_spending_plans() -> None:
    planned = design.plan(kpi("ctr"), inputs(stopping_rule="obrien_fleming", interim_looks=3))
    plan = stats.obrien_fleming_spending(3, alpha=0.05)
    assert planned.boundaries is not None
    assert planned.boundaries["method"] == plan.method
    assert [x["z_boundary"] for x in planned.boundaries["looks"]] == [
        look.z_boundary for look in plan.looks
    ]


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"baseline": Decimal("99.5")}, "effect_out_of_range"),
        ({"minimum_detectable_effect": Decimal(0)}, "validation_failed"),
        ({"alpha": Decimal("0.6")}, "validation_failed"),
        ({"baseline_sd": Decimal(1)}, "validation_failed"),
        ({"stopping_rule": "obrien_fleming"}, "validation_failed"),
        ({"interim_looks": 3}, "validation_failed"),
    ],
)
def test_an_impossible_design_is_refused_never_zero(over: dict[str, Any], code: str) -> None:
    with pytest.raises(design.DesignError) as raised:
        design.plan(kpi("ctr"), inputs(**over))
    assert raised.value.code == code
    with pytest.raises(design.DesignError) as no_sd:
        design.plan(kpi("engaged_sessions"), inputs())
    assert no_sd.value.code == "baseline_sd_required"


def test_the_design_hash_ignores_storage_scale_and_sees_every_arm() -> None:
    arm = design.ArmDesign(0, "A", True, UUID(int=1))
    fields = {"baseline": Decimal("5"), "alpha": Decimal("0.05")}
    same = {"baseline": Decimal("5.000000"), "alpha": Decimal("0.05000")}
    assert design.design_hash(fields, [arm]) == design.design_hash(same, [arm])
    other = design.ArmDesign(0, "A", True, UUID(int=2))
    assert design.design_hash(fields, [arm]) != design.design_hash(fields, [other])


def test_starting_a_content_experiment_spends_nothing_and_touches_no_platform() -> None:
    action = ACTION_TYPES[service.ACTION_TYPE]
    assert (action.spends, action.needs_integration, action.financial) == (False, False, False)
    assert action.permission == "planning.write"
    assert action.never_routine
    assert service.DEPARTMENT in action.departments


# --- through the API -----------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def body(arms: list[dict[str, Any]], **over: Any) -> dict[str, Any]:
    return {
        "name": "Caption A/B",
        "hypothesis": "A question in the first line gets more clicks than a statement.",
        "evidence_refs": ["kpi:ctr", "https://example.test/notes"],
        "kpi_key": "ctr",
        "baseline": "5",
        "minimum_detectable_effect": "1",
        "planned_start": "2027-02-01",
        "planned_end": "2027-02-28",
        "arms": arms,
        **over,
    }


async def two_arms(t: Team, test_db: DbHandles) -> list[dict[str, Any]]:
    a = await approved_adaptation(t, test_db)
    b = await approved_adaptation(t, test_db, copy={"text": "Cooler hills?"})
    return [
        {"name": "Statement", "is_control": True, "adaptation_id": a["id"]},
        {"name": "Question", "adaptation_id": b["id"]},
    ]


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def requests_for(t: Team, test_db: DbHandles, experiment_id: str) -> list[ActionRequest]:
    async with tenant_session(system(t), test_db.app_maker) as s:
        rows = await s.scalars(
            select(ActionRequest)
            .where(ActionRequest.action_type == "experiment.start")
            .where(ActionRequest.target_ref["experiment_id"].astext == experiment_id)
            .order_by(ActionRequest.created_at, ActionRequest.id)
        )
        return list(rows)


@pytest.mark.integration
async def test_a_draft_stores_the_sample_size_the_statistics_give(
    t: Team, test_db: DbHandles
) -> None:
    arms = await two_arms(t, test_db)
    made = await t.made("marketer", "POST", "/experiments", body(arms))
    expected = stats.sample_size_two_proportions(0.05, 0.06, alpha=0.05, power=0.8)
    size = made["sample_size"]
    assert (size["per_arm"], size["unit"], size["test"], size["method"]) == (
        expected.per_arm,
        "impressions",
        "two_proportions",
        expected.method,
    )
    assert (made["status"], made["kpi_version"], made["design_hash"]) == ("draft", 1, None)
    assert [a["name"] for a in made["arms"]] == ["Statement", "Question"]

    sequential = await t.made(
        "marketer",
        "PUT",
        f"/experiments/{made['id']}",
        body(arms, stopping_rule="obrien_fleming", interim_looks=4, alpha="0.01"),
    )
    plan = stats.obrien_fleming_spending(4, alpha=0.01)
    assert [round(x["z_boundary"], 6) for x in sequential["boundaries"]] == [
        round(look.z_boundary, 6) for look in plan.looks
    ]
    assert sequential["sample_size"]["per_arm"] == (
        stats.sample_size_two_proportions(0.05, 0.06, alpha=0.01, power=0.8).per_arm
    )

    paid = await t.call("marketer", "POST", "/experiments", body(arms, kind="paid"))
    assert (paid.status_code, paid.json()["code"]) == (422, "not_available_yet")
    no_sd = await t.call("marketer", "POST", "/experiments", body(arms, kpi_key="engaged_sessions"))
    assert (no_sd.status_code, no_sd.json()["code"]) == (422, "baseline_sd_required")
    unknown = await t.call("marketer", "POST", "/experiments", body(arms, kpi_key="nope"))
    assert (unknown.status_code, unknown.json()["code"]) == (422, "unknown_kpi")
    ref = body(arms, evidence_refs=["finding:00000000-0000-0000-0000-000000000001"])
    bad_ref = await t.call("marketer", "POST", "/experiments", ref)
    assert (bad_ref.status_code, bad_ref.json()["code"]) == (422, "unknown_evidence_ref")
    viewer = await t.call("viewer", "POST", "/experiments", body(arms))
    assert viewer.status_code == 403


@pytest.mark.integration
async def test_start_locks_the_design_and_a_running_design_cannot_change(
    t: Team, test_db: DbHandles
) -> None:
    arms = await two_arms(t, test_db)
    made = await t.made("marketer", "POST", "/experiments", body(arms[:1]))
    one_arm = await t.call("marketer", "POST", f"/experiments/{made['id']}/start")
    assert (one_arm.status_code, one_arm.json()["code"]) == (409, "not_ready")
    assert await requests_for(t, test_db, made["id"]) == []
    await t.made("marketer", "PUT", f"/experiments/{made['id']}", body(arms))

    started = await t.made("marketer", "POST", f"/experiments/{made['id']}/start", None)
    assert started["decision"] == "allow", started
    running = started["experiment"]
    assert running["status"] == "running"
    assert running["design_hash"]
    [request] = await requests_for(t, test_db, made["id"])
    assert (request.id, request.decision) == (UUID(started["action_request_id"]), "allow")
    assert request.payload["design_hash"] == running["design_hash"]

    edit = await t.call("marketer", "PUT", f"/experiments/{made['id']}", body(arms, baseline="6"))
    assert (edit.status_code, edit.json()["code"]) == (409, "design_locked")
    again = await t.call("marketer", "POST", f"/experiments/{made['id']}/start")
    assert (again.status_code, again.json()["code"]) == (409, "design_locked")

    # The database refuses it too, design and arms.
    for sql in (
        "UPDATE experiment SET baseline = 7 WHERE id = :id",
        "UPDATE experiment SET status = 'draft', design_hash = NULL WHERE id = :id",
        "UPDATE experiment_arm SET name = 'Other' WHERE experiment_id = :id",
    ):
        with pytest.raises(DBAPIError, match="keeps its"):
            async with tenant_session(system(t), test_db.app_maker) as s:
                await s.execute(text(sql), {"id": made["id"]})

    # The analysis's seam: the locked design, checked against its hash.
    async with tenant_session(system(t), test_db.app_maker) as s:
        locked = await service.locked_design(s, UUID(t.brand), UUID(made["id"]))
        assert [a.name for a in locked.arms] == ["Statement", "Question"]
    draft = await t.made("marketer", "POST", "/experiments", body(arms))
    async with tenant_session(system(t), test_db.app_maker) as s:
        with pytest.raises(ProblemError) as not_started:
            await service.locked_design(s, UUID(t.brand), UUID(draft["id"]))
    assert not_started.value.code == "not_started"

    stopped = await t.made(
        "marketer", "POST", f"/experiments/{made['id']}/stop", {"reason": "Wrong audience"}
    )
    assert (stopped["status"], stopped["stop_reason"]) == ("stopped", "Wrong audience")
    twice = await t.call("marketer", "POST", f"/experiments/{made['id']}/stop", {"reason": "x" * 5})
    assert (twice.status_code, twice.json()["code"]) == (409, "not_running")
    listed = (await t.call("viewer", "GET", "/experiments?status=stopped")).json()
    assert [x["id"] for x in listed] == [made["id"]]

    # The whole history: the first page of 50 can end before the stop.
    audit = await t.client.get(
        f"/api/v1/orgs/{t.org}/audit?limit=200", headers=auth(t.subs["owner"])
    )
    actions = [e["action"] for e in audit.json()["items"] if e["entity_id"] == made["id"]]
    for expected in (
        "experiment.created",
        "experiment.updated",
        "experiment.start_requested",
        "experiment.started",
        "experiment.stopped",
    ):
        assert expected in actions, actions


@pytest.mark.integration
async def test_the_gateway_decides_every_start(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    arms = await two_arms(t, test_db)
    owner_mfa = auth(t.subs["owner"], mfa=True)
    rule = {
        "id": "big-tests",
        "description": "Tests needing a large sample are approved",
        "scope": {"action_types": ["experiment.start"]},
        "when": {"kind": "number_above", "path": "required_sample_per_arm", "value": "1000"},
        "effect": "require_approval",
    }
    put = await client.put(
        f"/api/v1/orgs/{t.org}/governance/policies", json={"rules": [rule]}, headers=owner_mfa
    )
    assert put.status_code == 201, put.text

    made = await t.made("owner", "POST", "/experiments", body(arms))
    held = await t.made("owner", "POST", f"/experiments/{made['id']}/start", None)
    assert (held["decision"], held["experiment"]["status"]) == ("needs_approval", "draft")
    assert [r["code"] for r in held["reasons"]] == ["rule:big-tests"]
    # Asking again while it waits is the same request.
    waiting = await t.made("owner", "POST", f"/experiments/{made['id']}/start", None)
    assert waiting["action_request_id"] == held["action_request_id"]

    async with tenant_session(system(t), test_db.app_maker) as s:
        approval = await s.scalar(
            select(Approval).where(Approval.action_request_id == UUID(held["action_request_id"]))
        )
        assert approval is not None
    url = f"/api/v1/orgs/{t.org}/brands/{t.brand}/approvals/{approval.id}/decision"
    own = await client.post(url, json={"decision": "approve"}, headers=auth(t.subs["owner"]))
    assert (own.status_code, own.json()["code"]) == (403, "requester_cannot_approve")
    ok = await client.post(url, json={"decision": "approve"}, headers=auth(t.subs["approver"]))
    assert ok.status_code == 200, ok.text

    started = await t.made("owner", "POST", f"/experiments/{made['id']}/start", None)
    assert (started["decision"], started["experiment"]["status"]) == ("allow", "running")
    assert started["action_request_id"] == held["action_request_id"]

    # A pause refuses the start: the experiment stays a draft, the refusal recorded.
    pause = await client.post(
        f"/api/v1/orgs/{t.org}/governance/pauses",
        json={"scope_type": "brand", "brand_id": t.brand, "reason": "review all tests"},
        headers=auth(t.subs["owner"]),
    )
    assert pause.status_code == 201, pause.text
    other = await t.made("marketer", "POST", "/experiments", body(arms, baseline="10"))
    refused = await t.made("marketer", "POST", f"/experiments/{other['id']}/start", None)
    assert (refused["decision"], refused["experiment"]["status"]) == ("deny", "draft")
    assert refused["reasons"][-1]["code"] == "paused"
    # Each start is a gateway decision: a new request after a refusal.
    retried = await t.made("marketer", "POST", f"/experiments/{other['id']}/start", None)
    assert retried["decision"] == "deny"
    decided = await requests_for(t, test_db, other["id"])
    assert [r.decision for r in decided] == ["deny", "deny"]
    assert len({r.id for r in decided}) == 2


@pytest.mark.integration
async def test_experiments_stay_in_their_organization_and_brand(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    arms = await two_arms(t, test_db)
    made = await t.made("marketer", "POST", "/experiments", body(arms))
    other = await team(client, test_db)
    path = f"/experiments/{made['id']}"
    assert (await other.call("owner", "GET", path)).status_code == 404
    assert (await other.call("owner", "POST", f"{path}/start")).status_code == 404
    assert (await other.call("owner", "PUT", path, body([]))).status_code == 404
    assert (await other.call("owner", "GET", "/experiments")).json() == []
    # Another organization's adaptation is not an arm.
    stolen = await other.call("owner", "POST", "/experiments", body(arms))
    assert (stolen.status_code, stolen.json()["code"]) == (422, "unknown_adaptation")
    # Another brand of the same organization does not see it.
    brand = await client.post(
        f"/api/v1/orgs/{t.org}/brands", json={"name": "Second"}, headers=auth(t.subs["owner"])
    )
    assert brand.status_code == 201, brand.text
    second = f"/api/v1/orgs/{t.org}/brands/{brand.json()['id']}{path}"
    assert (await client.get(second, headers=auth(t.subs["owner"]))).status_code == 404
