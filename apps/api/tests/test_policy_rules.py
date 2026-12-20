"""Policy rules v1 (backlog 2.4.4): typed, versioned rules at gateway step 5, with a dry-run
mode."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.governance import approvals, policy, policy_store
from mos.iam.permissions import permissions_for
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of
from tests.test_api_governance import Org, publish, submit

BRAND = uuid4()
# Monday 2026-12-14, 10:00 in India.
MONDAY_10_IST = datetime(2026, 12, 14, 4, 30, tzinfo=UTC)


def subject(**fields: Any) -> policy.Subject:
    return policy.Subject(
        **{
            "brand_id": BRAND,
            "action_type": "content.publish",
            "department": "organic_social",
            "channel": "instagram",
            "payload": {"text": "Monsoon fares to Goa"},
            "estimated_cost_minor": None,
            "currency": None,
            "at": MONDAY_10_IST,
            **fields,
        }
    )


def rule(when: dict[str, Any], **fields: Any) -> policy.Rule:
    return policy.Rule.model_validate(
        {"id": "r1", "description": "Test rule", "when": when, "effect": "deny", **fields}
    )


def hit(when: dict[str, Any], **fields: Any) -> bool:
    return policy.matches(rule(when).when, subject(**fields))


# --- the rules themselves (no database) -----------------------------------------------------


def test_effects_scope_and_dry_run() -> None:
    terms = {"kind": "contains_terms", "terms": ["Goa"]}
    rules = policy.RuleSet(
        rules=(
            rule(terms, id="deny-goa"),
            rule(terms, id="ask-goa", effect="require_approval"),
            rule(terms, id="watch-goa", mode="dry_run"),
            rule(terms, id="ads-only", scope={"action_types": ["ads.pause"]}),
            rule(terms, id="other-brand", scope={"brand_ids": [str(uuid4())]}),
            rule(terms, id="this-channel", scope={"channels": ["instagram"]}),
        )
    )
    outcome = policy.evaluate(rules, "v3", subject())
    assert outcome.version == "v3"
    assert [r.code for r in outcome.denials] == ["rule:deny-goa", "rule:this-channel"]
    assert [r.code for r in outcome.approvals] == ["rule:ask-goa"]
    assert [r.message for r in outcome.dry_run] == ["Would deny: Test rule"]
    assert {r.step for r in (*outcome.denials, *outcome.approvals)} == {"policy"}
    assert policy.evaluate(rules, "v3", subject(payload={"text": "Jaipur"})) == policy.Outcome("v3")


def test_cost_above_treats_an_unknown_spend_as_over() -> None:
    limit = {"kind": "cost_above", "amount_minor": 500_000, "currency": "INR"}
    assert not hit(limit, estimated_cost_minor=500_000, currency="INR")
    assert hit(limit, estimated_cost_minor=500_001, currency="INR")
    assert hit(limit, estimated_cost_minor=1, currency="USD")
    # No estimate: unknown for an action that spends, nothing to limit for one that cannot.
    assert hit(limit, action_type="ads.budget_change", department="paid_media")
    assert not hit(limit)


def test_outside_hours_in_the_rule_s_time_zone() -> None:
    office = {
        "kind": "outside_hours",
        "timezone": "Asia/Kolkata",
        "start": "09:00",
        "end": "20:00",
        "days": [1, 2, 3, 4, 5],
    }

    def at(hour: int, minute: int = 0, day: int = 14) -> datetime:
        return datetime(2026, 12, day, hour, minute, tzinfo=UTC)

    assert not hit(office)  # Monday 10:00 IST
    assert not hit(office, at=at(3, 30))  # 09:00 IST: the start is inside
    assert hit(office, at=at(3, 29))  # 08:59 IST
    assert hit(office, at=at(14, 30))  # 20:00 IST: the end is outside
    assert hit(office, at=at(4, 30, day=13))  # Sunday
    assert hit(office, at=datetime(2026, 12, 18, 20, 0, tzinfo=UTC))  # Saturday 01:30 IST


def test_contains_terms_resists_disguises() -> None:
    banned = {"kind": "contains_terms", "terms": ["guaranteed returns", "cure"]}
    assert hit(banned, payload={"text": "GUARANTEED   Returns on every trip"})
    assert hit(banned, payload={"text": "guaranteed-returns"})
    assert hit(banned, payload={"text": "guaran\u200bteed returns"})
    assert hit(banned, payload={"caption": {"lines": ["ok", "A cure for boredom"]}})
    assert hit(banned, payload={"text": "\uff23\uff35\uff32\uff25 for boredom"})  # full-width
    assert not hit(banned, payload={"text": "Secure your seat"})
    assert not hit(banned, payload={"text": "Returns guaranteed", "count": 3})


def test_number_above_fails_safe() -> None:
    change = {"kind": "number_above", "path": "budget.change_percent", "value": "20"}
    assert not hit(change, payload={"budget": {"change_percent": 20}})
    assert not hit(change, payload={"budget": {"change_percent": "-35.5"}})
    assert hit(change, payload={"budget": {"change_percent": 20.01}})
    assert hit(change, payload={"budget": {}})
    assert hit(change, payload={"budget": {"change_percent": "lots"}})
    assert hit(change, payload={"budget": {"change_percent": True}})
    assert hit(change, payload={"budget": {"change_percent": "NaN"}})
    assert rule(change).when == policy.NumberAbove(
        kind="number_above", path="budget.change_percent", value=Decimal(20)
    )


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"scope": {"action_types": ["ads.launch_rocket"]}}, "unknown action types"),
        ({"scope": {"departments": ["finance"]}}, "unknown departments"),
        (
            {
                "when": {
                    "kind": "outside_hours",
                    "timezone": "Mars/Base",
                    "start": "9:00",
                    "end": "17:00",
                }
            },
            "time zone",
        ),
        (
            {
                "when": {
                    "kind": "outside_hours",
                    "timezone": "UTC",
                    "start": "18:00",
                    "end": "09:00",
                }
            },
            "start must be before end",
        ),
        ({"when": {"kind": "contains_terms", "terms": []}}, "at least 1"),
        ({"when": {"kind": "number_above", "path": "a..b", "value": 1}}, "pattern"),
        ({"effect": "allow"}, "effect"),
        ({"script": "rm -rf /"}, "Extra inputs"),
    ],
)
def test_invalid_rules_are_refused(body: dict[str, Any], message: str) -> None:
    raw = {
        "id": "r1",
        "description": "Test rule",
        "when": {"kind": "contains_terms", "terms": ["x"]},
    }
    with pytest.raises(ValidationError, match=message):
        policy.Rule.model_validate({**raw, "effect": "deny", **body})


def test_rule_ids_are_unique() -> None:
    terms = {"kind": "contains_terms", "terms": ["x"]}
    with pytest.raises(ValidationError, match="unique"):
        policy.RuleSet(rules=(rule(terms), rule(terms)))


# --- stored versions and the gateway ---------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    owner = new_sub()
    created = await new_org(client, owner)
    brand = await first_brand(client, owner, created["id"])
    return Org(owner, UUID(created["id"]), UUID(brand), await user_id_of(client, owner))


RULES: list[dict[str, Any]] = [
    {
        "id": "no-guarantees",
        "description": "Never promise guaranteed returns",
        "when": {"kind": "contains_terms", "terms": ["guaranteed"]},
        "effect": "deny",
    },
    {
        "id": "big-spend",
        "description": "Costs above 5,000 INR need approval",
        "scope": {"action_types": ["content.publish"]},
        "when": {"kind": "cost_above", "amount_minor": 500_000, "currency": "INR"},
        "effect": "require_approval",
    },
    {
        "id": "watch-goa",
        "description": "Goa posts need approval",
        "when": {"kind": "contains_terms", "terms": ["Goa"]},
        "effect": "require_approval",
        "mode": "dry_run",
    },
]


@pytest.mark.integration
async def test_policy_versions(client: AsyncClient, test_db: DbHandles, org: Org) -> None:
    url, h = f"{org.base}/governance/policies", auth(org.owner, mfa=True)
    empty = await client.get(url, headers=h)
    assert empty.json() == {"current": None, "versions": [], "can_change": True}

    first = await client.put(url, json={"rules": RULES, "note": "Launch rules"}, headers=h)
    assert first.status_code == 201, first.text
    assert (first.json()["version"], first.json()["rule_count"]) == (1, 3)
    same = await client.put(url, json={"rules": RULES}, headers=h)
    assert (same.status_code, same.json()["version"]) == (200, 1)
    second = await client.put(url, json={"rules": RULES[:1]}, headers=h)
    assert (second.status_code, second.json()["version"]) == (201, 2)

    viewer, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer")
    listed = (await client.get(url, headers=auth(viewer))).json()
    assert listed["current"]["version"] == 2
    assert [r["id"] for r in listed["current"]["rules"]] == ["no-guarantees"]
    assert [(v["version"], v["superseded_at"] is None) for v in listed["versions"]] == [
        (2, True),
        (1, False),
    ]
    assert listed["can_change"] is False
    assert (await client.put(url, json={"rules": []}, headers=auth(viewer))).status_code == 403
    duplicate = await client.put(url, json={"rules": [RULES[0], RULES[0]]}, headers=h)
    assert duplicate.status_code == 422
    # A made-up currency would make a cost rule match every cost: refused when saving.
    made_up = {**RULES[1], "when": {**RULES[1]["when"], "currency": "ZZZ"}}
    refused = await client.put(url, json={"rules": [made_up]}, headers=h)
    assert refused.status_code == 422
    assert "not a currency code" in refused.text

    limited, _ = await add_member(
        test_db, org.org_id, org.owner_id, "admin", brand_ids=[org.brand_id]
    )
    assert (await client.put(url, json={"rules": []}, headers=auth(limited))).status_code == 403
    assert (await client.get(url, headers=auth(limited))).json()["can_change"] is False
    agent = OrgContext(
        org_id=org.org_id,
        actor_type="agent",
        actor_id=UUID(int=9),
        role="owner",
        permissions=permissions_for("owner"),
    )
    with pytest.raises(ProblemError):
        async with tenant_session(agent, test_db.app_maker) as session:
            await policy_store.save(session, agent, policy.RuleSet())

    audit = await client.get(f"{org.base}/audit", headers=h)
    actions = [e["action"] for e in audit.json()["items"]]
    assert actions.count("governance.policy.changed") == 2


@pytest.mark.integration
async def test_a_stale_edit_is_refused(client: AsyncClient, test_db: DbHandles, org: Org) -> None:
    """The editor sends the whole rule set, so saving over a newer version would silently drop
    someone else's rule. The version it was edited from must still be current."""
    url, h = f"{org.base}/governance/policies", auth(org.owner, mfa=True)
    stale = await client.put(url, json={"rules": RULES, "expected_version": 1}, headers=h)
    assert stale.status_code == 409, stale.text
    assert (stale.json()["code"], stale.json()["detail"]) == (
        "concurrent_change",
        {"current_version": 0},
    )
    first = await client.put(url, json={"rules": RULES, "expected_version": 0}, headers=h)
    assert (first.status_code, first.json()["version"]) == (201, 1)

    # An admin saves version 2 while the owner still edits from version 1.
    admin, _ = await add_member(test_db, org.org_id, org.owner_id, "admin")
    theirs = await client.put(
        url, json={"rules": RULES[:2], "expected_version": 1}, headers=auth(admin, mfa=True)
    )
    assert (theirs.status_code, theirs.json()["version"]) == (201, 2)
    mine = await client.put(url, json={"rules": RULES[1:], "expected_version": 1}, headers=h)
    assert (mine.status_code, mine.json()["code"]) == (409, "concurrent_change")
    assert mine.json()["detail"] == {"current_version": 2}

    # Submitting what is already current is harmless, whatever version it names.
    again = await client.put(url, json={"rules": RULES[:2], "expected_version": 1}, headers=h)
    assert (again.status_code, again.json()["version"]) == (200, 2)
    listed = (await client.get(url, headers=h)).json()
    assert [v["version"] for v in listed["versions"]] == [2, 1]
    assert (
        await client.put(url, json={"rules": [], "expected_version": -1}, headers=h)
    ).status_code == 422


@pytest.mark.integration
async def test_the_gateway_applies_the_current_rules(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    before = await submit(test_db, org, publish(org, "p-0", payload={"text": "guaranteed fun"}))
    assert (before.request.decision, before.request.policy_version) == ("allow", "none")
    r = await client.put(
        f"{org.base}/governance/policies",
        json={"rules": RULES},
        headers=auth(org.owner, mfa=True),
    )
    assert r.status_code == 201, r.text

    denied = await submit(test_db, org, publish(org, "p-1", payload={"text": "Guaranteed fun"}))
    assert denied.request.decision == "deny"
    assert denied.request.policy_version == "v1"
    assert denied.request.reasons[-1] == {
        "step": "policy",
        "code": "rule:no-guarantees",
        "message": "Never promise guaranteed returns",
    }

    # A person's own request can need approval too, and then someone else approves it.
    costly = await submit(
        test_db,
        org,
        publish(
            org, "p-2", payload={"text": "Jaipur"}, estimated_cost_minor=900_000, currency="INR"
        ),
    )
    assert costly.request.decision == "needs_approval"
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        approval = await approvals.for_request(session, costly.request.id)
        assert approval is not None
        with pytest.raises(ProblemError) as own:
            await approvals.decide(session, org.ctx(), approval.id, approve=True)
    assert own.value.code == "requester_cannot_approve"

    # The dry-run rule is recorded and changes nothing.
    watched = await submit(test_db, org, publish(org, "p-3"))
    assert watched.request.decision == "allow"
    assert watched.request.policy_dry_run == [
        {
            "step": "policy",
            "code": "rule:watch-goa",
            "message": "Would need approval: Goa posts need approval",
        }
    ]
    listed = await client.get(
        f"{org.base}/brands/{org.brand_id}/action-requests", headers=auth(org.owner)
    )
    by_key = {a["idempotency_key"]: a for a in listed.json()}
    assert [d["code"] for d in by_key["p-3"]["policy_dry_run"]] == ["rule:watch-goa"]
    assert by_key["p-0"]["policy_dry_run"] == []


@pytest.mark.integration
async def test_versions_cannot_be_rewritten(
    client: AsyncClient, org: Org, test_db: DbHandles
) -> None:
    await client.put(
        f"{org.base}/governance/policies",
        json={"rules": RULES},
        headers=auth(org.owner, mfa=True),
    )
    for statement in (
        "UPDATE policy_set SET rules = '{}'::jsonb",
        "UPDATE policy_set SET version = 7",
        "DELETE FROM policy_set",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with tenant_session(org.ctx(), test_db.app_maker) as session:
                await session.execute(text(statement))


@pytest.mark.integration
async def test_an_earlier_version_is_shown_and_restored(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    url, h = f"{org.base}/governance/policies", auth(org.owner, mfa=True)
    ids = [r["id"] for r in RULES]
    await client.put(url, json={"rules": RULES, "expected_version": 0}, headers=h)
    await client.put(url, json={"rules": RULES[:1], "expected_version": 1}, headers=h)

    # Any member reads any version, current or not.
    viewer, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer")
    old = await client.get(f"{url}/1", headers=auth(viewer))
    assert old.status_code == 200, old.text
    assert old.json()["version"] == 1
    assert [r["id"] for r in old.json()["rules"]] == ids
    assert old.json()["superseded_at"] is not None
    assert (await client.get(f"{url}/2", headers=h)).json()["superseded_at"] is None
    assert (await client.get(f"{url}/3", headers=h)).status_code == 404
    assert (await client.get(f"{url}/0", headers=h)).status_code == 422

    # Only people who may change the rules restore them, with a recent second factor.
    restore = f"{url}/1/restore"
    assert (
        await client.post(restore, json={"expected_version": 2}, headers=auth(viewer, mfa=True))
    ).status_code == 403
    limited, _ = await add_member(
        test_db, org.org_id, org.owner_id, "admin", brand_ids=[org.brand_id]
    )
    assert (
        await client.post(restore, json={"expected_version": 2}, headers=auth(limited, mfa=True))
    ).status_code == 403
    no_mfa = await client.post(restore, json={"expected_version": 2}, headers=auth(org.owner))
    assert (no_mfa.status_code, no_mfa.json()["code"]) == (401, "insufficient_user_authentication")
    # From a version that is no longer current: refused, like any stale edit.
    stale = await client.post(restore, json={"expected_version": 1}, headers=h)
    assert (stale.status_code, stale.json()["code"]) == (409, "concurrent_change")
    assert (
        await client.post(f"{url}/7/restore", json={"expected_version": 2}, headers=h)
    ).status_code == 404
    assert (await client.get(url, headers=h)).json()["current"]["version"] == 2

    restored = await client.post(restore, json={"expected_version": 2}, headers=h)
    assert restored.status_code == 201, restored.text
    assert (restored.json()["version"], restored.json()["note"]) == (3, "Restored version 1")
    assert [r["id"] for r in restored.json()["rules"]] == ids
    # Again: already current, nothing new and no second factor needed.
    again = await client.post(restore, json={"expected_version": 3}, headers=auth(org.owner))
    assert (again.status_code, again.json()["version"]) == (200, 3)
    listed = (await client.get(url, headers=h)).json()
    assert [v["version"] for v in listed["versions"]] == [3, 2, 1]

    events = (await client.get(f"{org.base}/audit", headers=h)).json()["items"]
    changes = [e["data"] for e in events if e["action"] == "governance.policy.changed"]
    assert sorted((c["version"], c.get("restored_from")) for c in changes) == [
        (1, None),
        (2, None),
        (3, 1),
    ]

    # Another organization's numbers are its own.
    other = new_sub()
    created = await new_org(client, other)
    assert (
        await client.get(f"/api/v1/orgs/{created['id']}/governance/policies/1", headers=auth(other))
    ).status_code == 404


@pytest.mark.integration
async def test_a_version_in_an_unreadable_format_is_not_restored(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    url, h = f"{org.base}/governance/policies", auth(org.owner, mfa=True)
    await client.put(url, json={"rules": RULES[:1], "expected_version": 0}, headers=h)
    async with test_db.owner_engine.begin() as conn:  # as if saved by an older release
        await conn.execute(
            text(
                "INSERT INTO policy_set (id, organization_id, version, rules, created_by, "
                "superseded_at) VALUES (gen_random_uuid(), :o, 9, CAST(:r AS jsonb), :u, now())"
            ),
            {"o": org.org_id, "u": org.owner_id, "r": '{"rules": [{"id": "x", "when": 1}]}'},
        )
    refused = await client.post(f"{url}/9/restore", json={"expected_version": 1}, headers=h)
    assert (refused.status_code, refused.json()["code"]) == (409, "policy_version_unreadable")
    assert (await client.get(url, headers=h)).json()["current"]["version"] == 1
