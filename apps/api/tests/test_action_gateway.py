"""Action Gateway decision matrix (backlog 2.4.1, P2 exit criterion 3).

Every action type, requester and autonomy level is checked against AUTONOMY_POLICY.md, then
properties that must hold for any combination of facts.
"""

from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from mos.governance.catalog import ACTION_TYPES, DEPARTMENTS, ActionType
from mos.governance.gateway import (
    Facts,
    GatewayRequest,
    Reason,
    Requester,
    Verdict,
    evaluate,
)
from mos.iam.permissions import PERMISSIONS

ALL_TYPES = sorted(ACTION_TYPES)
STRICTNESS = {"allow": 0, "needs_approval": 1, "deny": 2}


def person(*permissions: str) -> Requester:
    return Requester("user", "user-1", permissions=frozenset(permissions))


def agent(*delegated: str) -> Requester:
    return Requester("agent", "d6.channel_specialist@1", delegated=frozenset(delegated))


def request(
    action: ActionType, requester: Requester, channel: str | None = "instagram"
) -> GatewayRequest:
    return GatewayRequest(action.key, sorted(action.departments)[0], channel, requester)


# Everything in order: the only thing left to decide is the requester and autonomy.
CLEAR = Facts(integration="connected", budget_reserved=True, routine=True)


def codes(verdict: Verdict) -> list[str]:
    return [r.code for r in verdict.reasons]


# --- the matrix ----------------------------------------------------------------------------


def expected_for_agent(action: ActionType, level: int, routine: bool) -> str:
    """AUTONOMY_POLICY.md §1 and §3, written out as the policy states it."""
    if action.always_human or level == 1:
        return "deny"
    if level in (2, 3):
        return "needs_approval"
    if level == 4:
        ok = routine and not action.never_routine and action.allow_from_level <= 4
        return "allow" if ok else "needs_approval"
    # L5 runs non-routine actions too, except those that run alone only when routine.
    return "allow" if routine or not action.routine_only else "needs_approval"


@pytest.mark.parametrize("key", ALL_TYPES)
@pytest.mark.parametrize("level", [1, 2, 3, 4, 5])
@pytest.mark.parametrize("routine", [True, False])
def test_agent_matrix(key: str, level: int, routine: bool) -> None:
    action = ACTION_TYPES[key]
    facts = replace(CLEAR, autonomy_level=level, routine=routine)
    verdict = evaluate(request(action, agent(key)), facts)
    assert verdict.decision == expected_for_agent(action, level, routine), codes(verdict)
    assert verdict.autonomy_level == level


@pytest.mark.parametrize("key", ALL_TYPES)
def test_people_with_the_permission_are_not_limited_by_autonomy(key: str) -> None:
    action = ACTION_TYPES[key]
    for level in (1, 5):
        verdict = evaluate(
            request(action, person(action.permission)), replace(CLEAR, autonomy_level=level)
        )
        assert verdict == Verdict("allow", (), None)
    without = evaluate(request(action, person()), CLEAR)
    assert (without.decision, codes(without)) == ("deny", ["missing_permission"])


def test_catalogue_is_consistent() -> None:
    for action in ACTION_TYPES.values():
        assert action.permission in PERMISSIONS, action.key
        assert action.departments <= set(DEPARTMENTS), action.key
        assert action.allow_from_level in (4, 5)
        # Spending is financial; anything spending must pass the budget step.
        assert not action.spends or action.financial, action.key
    # AUTONOMY_POLICY.md §4: integration connect/revoke are always human.
    assert {k for k, a in ACTION_TYPES.items() if a.always_human} == {
        "integration.connect",
        "integration.revoke",
        # A person's own digest (backlog I.1.3): never asked for by an agent.
        "email.approval_digest",
        # The same list on WhatsApp (backlog I.1.4).
        "whatsapp.approval_digest",
        # A person's own morning email of The Daily Grow.
        "email.daily_grow",
    }
    assert ACTION_TYPES["ads.create_campaign"].never_routine
    assert ACTION_TYPES["strategy.revise"].allow_from_level == 5
    # §3: calendar entries within 48 hours never change without a person, at any level.
    # A reply in someone else's community runs alone only when routine (backlog 6.8.4).
    assert {k for k, a in ACTION_TYPES.items() if a.routine_only} == {
        "calendar.revise_future",
        "community.external_reply",
    }
    for action in ACTION_TYPES.values():
        assert not (action.routine_only and action.never_routine), action.key


@pytest.mark.parametrize("level", [4, 5])
def test_calendar_changes_within_48_hours_wait_for_a_person(level: int) -> None:
    action = ACTION_TYPES["calendar.revise_future"]
    near = evaluate(
        request(action, agent(action.key)), replace(CLEAR, autonomy_level=level, routine=False)
    )
    assert (near.decision, codes(near)) == ("needs_approval", ["not_routine"])
    ahead = evaluate(
        request(action, agent(action.key)), replace(CLEAR, autonomy_level=level, routine=True)
    )
    assert ahead.decision == "allow"


@pytest.mark.parametrize("level", [1, 2, 3, 4, 5])
def test_a_reply_where_ai_written_replies_are_not_allowed_is_refused_at_every_level(
    level: int,
) -> None:
    action = ACTION_TYPES["community.external_reply"]
    rule = Reason("rules", "ai_replies_not_allowed", "this community allows no AI replies")
    facts = replace(CLEAR, autonomy_level=level, routine=True, refusals=(rule,))
    by_agent = evaluate(request(action, agent(action.key), "reddit"), facts)
    assert (by_agent.decision, codes(by_agent)[-1]) == ("deny", "ai_replies_not_allowed")
    by_person = evaluate(request(action, person(action.permission), "reddit"), facts)
    assert (by_person.decision, codes(by_person)) == ("deny", ["ai_replies_not_allowed"])
    # A pause still comes first.
    paused = evaluate(request(action, agent(action.key)), replace(facts, paused_at="org"))
    assert codes(paused) == ["paused"]


# --- each step -----------------------------------------------------------------------------


@pytest.mark.parametrize("scope", ["global", "org", "brand", "department", "channel", "campaign"])
def test_pause_denies_everyone_first(scope: str) -> None:
    action = ACTION_TYPES["content.publish"]
    for requester in (person(action.permission), agent(action.key)):
        verdict = evaluate(
            request(action, requester), replace(CLEAR, paused_at=scope, autonomy_level=5)
        )
        assert verdict.decision == "deny"
        assert verdict.reasons[-1] == Reason(
            "pause", "paused", f"actions are paused at {scope} scope"
        )


def by_pause() -> Requester:
    return Requester("pause", "pause-1")


def by_budget() -> Requester:
    return Requester("budget", "budget-1")


@pytest.mark.parametrize("scope", ["global", "org", "brand", "department", "channel", "campaign"])
def test_a_safety_action_runs_under_a_pause_and_a_suspension(scope: str) -> None:
    action = ACTION_TYPES["ads.pause"]
    assert action.safety
    assert [k for k, a in ACTION_TYPES.items() if a.safety] == ["ads.pause"]
    stopped = replace(CLEAR, paused_at=scope, suspended=True)
    for requester in (person(action.permission), by_pause()):
        assert evaluate(request(action, requester, "meta_ads"), stopped).decision == "allow"
    # Its other steps still hold: a person needs the permission, the account a connection.
    assert codes(evaluate(request(action, person(), "meta_ads"), stopped)) == ["missing_permission"]
    assert codes(
        evaluate(
            request(action, by_pause(), "meta_ads"), replace(stopped, integration="not_connected")
        )
    ) == ["integration_not_connected"]


def test_a_pause_asks_only_for_safety_actions_and_its_policy_is_the_pause() -> None:
    for key, action in ACTION_TYPES.items():
        verdict = evaluate(request(action, by_pause()), CLEAR)
        if action.safety:
            assert verdict.decision == "allow", key
        else:
            assert codes(verdict)[-1] in ("pause_safety_only",), key
    ruled = replace(
        CLEAR,
        policy_denials=(Reason("policy", "blocked", "x"),),
        policy_approvals=(Reason("policy", "review", "y"),),
    )
    action = ACTION_TYPES["ads.pause"]
    assert evaluate(request(action, by_pause()), ruled).decision == "allow"
    assert evaluate(request(action, person(action.permission)), ruled).decision == "deny"


def test_a_reached_budget_asks_only_for_safety_actions_like_a_pause() -> None:
    for key, action in ACTION_TYPES.items():
        verdict = evaluate(request(action, by_budget()), CLEAR)
        if action.safety:
            assert verdict.decision == "allow", key
        else:
            assert codes(verdict)[-1] == "budget_safety_only", key
    ruled = replace(
        CLEAR,
        paused_at="org",
        policy_denials=(Reason("policy", "blocked", "x"),),
        policy_approvals=(Reason("policy", "review", "y"),),
    )
    action = ACTION_TYPES["ads.pause"]
    assert evaluate(request(action, by_budget()), ruled).decision == "allow"
    disconnected = replace(CLEAR, integration="not_connected")
    assert codes(evaluate(request(action, by_budget(), "meta_ads"), disconnected)) == [
        "integration_not_connected"
    ]


def test_suspended_organization_denies_everyone_before_anything_else() -> None:
    action = ACTION_TYPES["content.publish"]
    for requester in (person(action.permission), agent(action.key)):
        verdict = evaluate(
            request(action, requester),
            replace(CLEAR, suspended=True, paused_at="org", autonomy_level=5),
        )
        assert verdict.decision == "deny"
        assert verdict.reasons[-1].code == "organization_suspended"


@pytest.mark.parametrize("state", ["not_connected", "token_expired", "scope_missing"])
def test_integration_must_be_connected(state: str) -> None:
    action = ACTION_TYPES["content.publish"]
    verdict = evaluate(
        request(action, person(action.permission)),
        replace(CLEAR, integration=state),  # type: ignore[arg-type]
    )
    assert codes(verdict) == [f"integration_{state}"]
    # Internal actions do not need one.
    internal = ACTION_TYPES["calendar.revise_future"]
    verdict = evaluate(
        request(internal, person(internal.permission)),
        replace(CLEAR, integration=state),  # type: ignore[arg-type]
    )
    assert verdict.decision == "allow"


def test_unknown_action_and_wrong_department() -> None:
    verdict = evaluate(
        GatewayRequest("ads.launch_rocket", "paid_media", None, person(*PERMISSIONS)), CLEAR
    )
    assert codes(verdict) == ["unknown_action_type"]
    verdict = evaluate(GatewayRequest("ads.pause", "community", None, person(*PERMISSIONS)), CLEAR)
    assert codes(verdict) == ["department_not_allowed"]


def test_agents_need_delegation() -> None:
    action = ACTION_TYPES["community.reply"]
    verdict = evaluate(request(action, agent("content.publish")), replace(CLEAR, autonomy_level=5))
    assert codes(verdict) == ["not_delegated"]


def test_policy_denial_wins_over_approvals_and_approvals_add_up() -> None:
    action = ACTION_TYPES["content.publish"]
    rule = Reason("policy", "sensitive_topic", "mentions a medical claim")
    denied = evaluate(
        request(action, agent(action.key)),
        replace(CLEAR, autonomy_level=3, policy_denials=(rule,)),
    )
    assert denied.decision == "deny"
    assert codes(denied) == ["approval_required", "sensitive_topic"]
    held = evaluate(
        request(action, agent(action.key)),
        replace(CLEAR, autonomy_level=5, policy_approvals=(rule,)),
    )
    assert (held.decision, codes(held)) == ("needs_approval", ["sensitive_topic"])


@pytest.mark.parametrize("key", [k for k, a in ACTION_TYPES.items() if a.spends])
def test_spending_needs_a_budget_reservation_for_everyone(key: str) -> None:
    action = ACTION_TYPES[key]
    for requester in (person(action.permission), agent(key)):
        verdict = evaluate(
            request(action, requester), replace(CLEAR, autonomy_level=5, budget_reserved=False)
        )
        assert (verdict.decision, codes(verdict)[-1]) == ("deny", "budget_unavailable")


@pytest.mark.parametrize("key", ["ads.create_campaign", "ads.budget_change"])
@pytest.mark.parametrize("level", [2, 3, 4, 5])
def test_an_agents_first_spend_on_an_ad_account_waits_for_a_person(key: str, level: int) -> None:
    action = ACTION_TYPES[key]
    first = replace(CLEAR, autonomy_level=level, first_spend=True)
    verdict = evaluate(request(action, agent(key)), first)
    assert verdict.decision == "needs_approval"
    assert "first_spend" in codes(verdict)
    # A person spending on it is the person: their own request runs.
    assert evaluate(request(action, person(action.permission)), first).decision == "allow"


def test_pausing_ads_needs_no_budget() -> None:
    action = ACTION_TYPES["ads.pause"]
    verdict = evaluate(request(action, person("ads.manage")), replace(CLEAR, budget_reserved=False))
    assert verdict.decision == "allow"


@pytest.mark.parametrize("key", ["ads.resume", "ads.creative_swap", "ads.audience_change"])
def test_ad_changes_that_spend_nothing_new_need_no_budget_but_are_never_safety(key: str) -> None:
    """A resume, a creative swap and an audience change state no spend: the launch's
    reservation still holds the campaign's days. They are public-facing and financial, so a
    pause refuses them (only ads.pause is a safety action)."""
    action = ACTION_TYPES[key]
    assert (action.spends, action.safety, action.public_facing, action.financial) == (
        False,
        False,
        True,
        True,
    )
    no_hold = replace(CLEAR, budget_reserved=False)
    assert evaluate(request(action, person("ads.manage")), no_hold).decision == "allow"
    paused = replace(no_hold, paused_at="brand")
    assert evaluate(request(action, person("ads.manage")), paused).decision == "deny"


# --- properties ----------------------------------------------------------------------------

facts_strategy = st.builds(
    Facts,
    suspended=st.sampled_from([False, False, False, True]),
    paused_at=st.sampled_from([None, None, "org", "brand", "channel"]),
    integration=st.sampled_from(["connected", "connected", "not_connected", "token_expired"]),
    autonomy_level=st.integers(1, 5),
    routine=st.booleans(),
    policy_denials=st.sampled_from([(), (Reason("policy", "blocked", "x"),)]),
    policy_approvals=st.sampled_from([(), (Reason("policy", "review", "y"),)]),
    budget_reserved=st.booleans(),
    first_spend=st.booleans(),
)
requester_strategy = st.one_of(
    st.builds(lambda p: person(*p), st.frozensets(st.sampled_from(sorted(PERMISSIONS)))),
    st.builds(lambda d: agent(*d), st.frozensets(st.sampled_from(ALL_TYPES))),
    st.just(Requester("pause", "pause-1")),
)


@given(st.sampled_from(ALL_TYPES), requester_strategy, facts_strategy)
def test_allow_needs_every_condition(key: str, requester: Requester, facts: Facts) -> None:
    action = ACTION_TYPES[key]
    verdict = evaluate(request(action, requester), facts)
    if verdict.decision == "allow":
        assert action.safety or not facts.suspended
        assert action.safety or facts.paused_at is None
        assert not action.needs_integration or facts.integration == "connected"
        assert requester.type == "pause" or not facts.policy_denials
        assert requester.type == "pause" or not facts.policy_approvals
        assert not action.spends or facts.budget_reserved
        if requester.type == "pause":
            assert action.safety
        elif requester.type == "agent":
            assert not action.always_human
            assert key in requester.delegated
            assert facts.autonomy_level >= action.allow_from_level
            assert not (action.spends and facts.first_spend)
        else:
            assert action.permission in requester.permissions
    if (facts.suspended or facts.paused_at is not None) and not action.safety:
        assert verdict.decision == "deny"
    if requester.type == "agent" and facts.autonomy_level == 1:
        assert verdict.decision == "deny"
    # Every refusal or hold says why.
    assert (verdict.decision == "allow") == (verdict.reasons == ())


@given(st.sampled_from(ALL_TYPES), st.integers(1, 4), facts_strategy)
def test_raising_autonomy_never_makes_a_decision_stricter(
    key: str, level: int, facts: Facts
) -> None:
    action = ACTION_TYPES[key]
    lower = evaluate(request(action, agent(key)), replace(facts, autonomy_level=level))
    higher = evaluate(request(action, agent(key)), replace(facts, autonomy_level=level + 1))
    assert STRICTNESS[higher.decision] <= STRICTNESS[lower.decision]
