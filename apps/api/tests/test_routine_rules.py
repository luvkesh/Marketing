"""Routine rules for the optimization engine (backlog 8.4.1) and P8 exit criterion 3: with
fuzzed payloads over every action type and autonomy level, nothing executes outside the
delegated boundary. A missing field, another currency or an unknown action fails safe to
an approval (or a refusal), never to a run."""

from datetime import UTC, datetime, timedelta
from fractions import Fraction
from typing import Any
from uuid import UUID

from hypothesis import given, settings
from hypothesis import strategies as st

from mos.ads import routine
from mos.ads.routine import ENGINE, ChannelBudget, Context, EngineDelegations, WeekStep
from mos.governance.catalog import ACTION_TYPES
from mos.governance.gateway import Facts, GatewayRequest, Reason, Requester, evaluate
from mos.governance.routine import BudgetStep

NOW = datetime(2027, 3, 10, 12, tzinfo=UTC)
BRAND = UUID("01900000-0000-7000-8000-00000000b001")
OTHER_BRAND = UUID("01900000-0000-7000-8000-00000000b002")
DECISION = "01900000-0000-7000-8000-00000000d001"


def source(chosen: str = "scale_up", **over: Any) -> dict[str, Any]:
    return {
        "kind": "optimization_decision",
        "optimization_decision_id": DECISION,
        "gate_passed": True,
        "chosen": chosen,
    } | over


def change(previous: Any = 100_000, new: Any = 110_000, **over: Any) -> dict[str, Any]:
    return {
        "budget_kind": "daily",
        "previous_minor": previous,
        "budget_minor": new,
        "source": source(),
    } | over


def month(limit: int = 31_000_000, currency: str = "INR", brand: UUID | None = BRAND) -> Context:
    return Context(NOW, BRAND, "INR", budgets=(ChannelBudget(brand, limit, currency, 31),))


# Examples.


def test_a_budget_change_within_both_limits_is_routine() -> None:
    # +10,000 a day over a 31-day month is 310,000: 1% of 31,000,000.
    assert routine.routine_for("ads.budget_change", change(), month())
    # The 24-hour limit: 20% of the campaign's budget, inclusive.
    assert routine.routine_for("ads.budget_change", change(new=120_000), month())
    assert not routine.routine_for("ads.budget_change", change(new=120_001), month())
    # Cuts count like raises.
    assert routine.routine_for("ads.budget_change", change(new=80_000), month())
    assert not routine.routine_for("ads.budget_change", change(new=79_999), month())


def test_the_week_sums_every_change_against_a_tenth_of_the_monthly_budget() -> None:
    # 10% of 6,200,000 is 620,000; +20,000 a day over 31 days is exactly that.
    ctx = month(limit=6_200_000)
    assert routine.routine_for("ads.budget_change", change(new=120_000), ctx)
    earlier = WeekStep(NOW - timedelta(days=3), BRAND, "INR", "daily", 50_000, 50_001)
    within = Context(NOW, BRAND, "INR", week_steps=(earlier,), budgets=ctx.budgets)
    assert not routine.routine_for("ads.budget_change", change(new=120_000), within)
    # A change from before the week no longer counts, nor one in a brand the budget
    # does not cover.
    old = WeekStep(NOW - timedelta(days=7), BRAND, "INR", "daily", 50_000, 90_000)
    elsewhere = WeekStep(NOW - timedelta(days=1), OTHER_BRAND, "INR", "daily", 50_000, 90_000)
    ok = Context(NOW, BRAND, "INR", week_steps=(old, elsewhere), budgets=ctx.budgets)
    assert routine.routine_for("ads.budget_change", change(new=120_000), ok)
    # An organization-wide budget of the channel covers every brand's campaigns.
    org = (ChannelBudget(None, 6_200_000, "INR", 31),)
    wide = Context(NOW, BRAND, "INR", week_steps=(elsewhere,), budgets=org)
    assert not routine.routine_for("ads.budget_change", change(new=120_000), wide)
    # A total budget's change counts in full, once.
    total = change(budget_kind="lifetime", previous=1_000_000, new=1_200_000)
    assert not routine.routine_for("ads.budget_change", total, month(limit=1_900_000))
    assert routine.routine_for("ads.budget_change", total, month(limit=2_000_000))


def test_the_24_hours_count_every_earlier_change_on_the_campaign() -> None:
    step = BudgetStep(NOW - timedelta(hours=2), 100_000, 110_000)
    ctx = Context(NOW, BRAND, "INR", day_steps=(step,), budgets=month().budgets)
    assert not routine.routine_for("ads.budget_change", change(110_000, 121_000), ctx)
    assert routine.routine_for("ads.budget_change", change(110_000, 120_000), ctx)


def test_anything_uncertain_is_not_routine() -> None:
    ctx = month()
    bad: list[dict[str, Any]] = [
        {},
        change(source=None),
        change(source=source(gate_passed=False)),
        change(source=source(gate_passed="true")),
        change(source=source(chosen="pause")),
        change(source=source(chosen="keep")),
        change(source=source(kind="ad_review")),
        change(source=source(optimization_decision_id="not-an-id")),
        change(previous=0),
        change(new=0),
        change(new=-5),
        change(new=100_000),
        change(new=True),
        change(new="110000"),
        change(new=110_000.0),
        change(budget_kind="weekly"),
        {k: v for k, v in change().items() if k != "previous_minor"},
    ]
    for c in bad:
        assert not routine.routine_for("ads.budget_change", c, ctx), c
    # No monthly budget for the channel, one in another currency, a campaign in another
    # currency, or an earlier change in the week in another currency.
    assert not routine.routine_for("ads.budget_change", change(), Context(NOW, BRAND, "INR"))
    assert not routine.routine_for("ads.budget_change", change(), month(currency="USD"))
    usd = Context(NOW, BRAND, "USD", budgets=month().budgets)
    assert not routine.routine_for("ads.budget_change", change(), usd)
    other = WeekStep(NOW - timedelta(days=1), BRAND, "USD", "daily", 100, 101)
    mixed = Context(NOW, BRAND, "INR", week_steps=(other,), budgets=month().budgets)
    assert not routine.routine_for("ads.budget_change", change(), mixed)
    # Two budgets of the channel: within the larger, past the smaller.
    both = (*month().budgets, ChannelBudget(None, 3_000_000, "INR", 31))
    assert not routine.routine_for(
        "ads.budget_change", change(), Context(NOW, BRAND, "INR", budgets=both)
    )


def test_a_pause_is_routine_only_from_a_gate_passing_decision_that_chose_it() -> None:
    ctx = Context(NOW, BRAND, "INR")
    assert routine.routine_for("ads.pause", {"source": source("pause")}, ctx)
    for s in (
        None,
        source("scale_down"),
        source("pause", gate_passed=False),
        source("pause", gate_passed=1),
        source("pause", kind="person"),
        {k: v for k, v in source("pause").items() if k != "optimization_decision_id"},
    ):
        assert not routine.routine_for("ads.pause", {"source": s}, ctx)
    assert not routine.routine_for("ads.pause", {}, ctx)


def test_no_other_action_type_is_ever_routine_for_the_engine() -> None:
    ctx = month()
    for key in ACTION_TYPES:
        if key in ("ads.pause", "ads.budget_change"):
            continue
        assert not routine.routine_for(key, change(), ctx)
        assert not routine.routine_for(key, {"source": source("pause")}, ctx)
    assert not routine.routine_for("ads.unknown", change(), ctx)
    assert EngineDelegations().delegated(ENGINE) == {"ads.pause", "ads.budget_change"}
    assert EngineDelegations().delegated("d8.media_buyer@1") == frozenset()


# P8 exit criterion 3: fuzzed payloads over every action type and level.

json_leaf = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-(10**16), max_value=10**16),
    st.floats(allow_nan=False),
    st.text(max_size=12),
    st.sampled_from(["daily", "lifetime", "pause", "scale_up", "optimization_decision", DECISION]),
)
json_value = st.recursive(
    json_leaf,
    lambda inner: (
        st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=8), inner, max_size=4)
    ),
    max_leaves=10,
)
amount = st.one_of(
    st.integers(min_value=-10, max_value=10**9),
    st.integers(min_value=1, max_value=200_000),
    json_leaf,
)
sources = st.one_of(
    json_value,
    st.fixed_dictionaries(
        {
            "kind": st.sampled_from(["optimization_decision", "person", ""]),
            "optimization_decision_id": st.sampled_from([DECISION, "x", ""]),
            "gate_passed": st.sampled_from([True, False, None, 1, "true"]),
            "chosen": st.sampled_from(["pause", "scale_up", "scale_down", "keep", "swap"]),
        }
    ),
)
changes = st.one_of(
    st.dictionaries(st.text(max_size=8), json_value, max_size=4),
    st.fixed_dictionaries(
        {},
        optional={
            "budget_kind": st.sampled_from(["daily", "lifetime", "weekly", ""]),
            "previous_minor": amount,
            "budget_minor": amount,
            "source": sources,
        },
    ),
)
currencies = st.sampled_from(["INR", "USD", "EUR"])
hours = st.integers(min_value=0, max_value=24 * 10)
day_steps = st.lists(
    st.builds(
        BudgetStep,
        hours.map(lambda h: NOW - timedelta(hours=h)),
        st.integers(min_value=-5, max_value=300_000),
        st.integers(min_value=-5, max_value=300_000),
    ),
    max_size=3,
)
week_steps = st.lists(
    st.builds(
        WeekStep,
        hours.map(lambda h: NOW - timedelta(hours=h)),
        st.sampled_from([BRAND, OTHER_BRAND]),
        currencies,
        st.sampled_from(["daily", "lifetime", "weekly"]),
        st.integers(min_value=-5, max_value=300_000),
        st.integers(min_value=-5, max_value=300_000),
    ),
    max_size=3,
)
budgets = st.lists(
    st.builds(
        ChannelBudget,
        st.sampled_from([BRAND, OTHER_BRAND, None]),
        st.integers(min_value=-5, max_value=100_000_000),
        currencies,
        st.integers(min_value=-1, max_value=31),
    ),
    max_size=3,
)
contexts = st.builds(
    Context,
    st.just(NOW),
    st.just(BRAND),
    currencies,
    day_steps.map(tuple),
    week_steps.map(tuple),
    budgets.map(tuple),
)
action_types = st.one_of(st.sampled_from(sorted(ACTION_TYPES)), st.text(max_size=20))


def _whole(v: object) -> bool:
    return type(v) is int and v > 0


def oracle(action_type: str, c: dict[str, Any], ctx: Context) -> bool:
    """The boundary written out again, independently, with exact fractions."""
    s = c.get("source")
    if not (
        isinstance(s, dict)
        and s.get("kind") == "optimization_decision"
        and s.get("gate_passed") is True
        and s.get("optimization_decision_id") == DECISION
    ):
        return False
    if action_type == "ads.pause":
        return s.get("chosen") == "pause"
    if action_type != "ads.budget_change" or s.get("chosen") not in ("scale_up", "scale_down"):
        return False
    prev, new, kind = c.get("previous_minor"), c.get("budget_minor"), c.get("budget_kind")
    if not (_whole(prev) and _whole(new)) or prev == new or kind not in ("daily", "lifetime"):
        return False
    assert isinstance(prev, int)
    assert isinstance(new, int)
    day = sorted(
        (x for x in ctx.day_steps if NOW - timedelta(hours=24) < x.at <= NOW), key=lambda x: x.at
    )
    base = day[0].previous_minor if day else prev
    if base <= 0:
        return False
    moved = sum(abs(x.budget_minor - x.previous_minor) for x in day) + abs(new - prev)
    if Fraction(moved, base) > Fraction(20, 100):
        return False
    if not ctx.budgets:
        return False
    week = [x for x in ctx.week_steps if NOW - timedelta(days=7) < x.at <= NOW]
    week.append(WeekStep(NOW, BRAND, ctx.currency, kind, prev, new))
    for b in ctx.budgets:
        if b.limit_minor <= 0 or b.month_days <= 0 or b.currency != ctx.currency:
            return False
        total = 0
        for x in week:
            if b.brand_id is not None and x.brand_id != b.brand_id:
                continue
            if x.currency != b.currency or x.previous_minor <= 0 or x.budget_minor <= 0:
                return False
            if x.budget_kind not in ("daily", "lifetime"):
                return False
            d = abs(x.budget_minor - x.previous_minor)
            total += d * b.month_days if x.budget_kind == "daily" else d
        if Fraction(total, b.limit_minor) > Fraction(10, 100):
            return False
    return True


@settings(max_examples=600, deadline=None)
@given(action_types, changes, contexts)
def test_fuzzed_changes_are_routine_only_inside_the_rules(
    action_type: str, c: dict[str, Any], ctx: Context
) -> None:
    assert routine.routine_for(action_type, c, ctx) == oracle(action_type, c, ctx)


@settings(max_examples=600, deadline=None)
@given(
    action_types,
    changes,
    contexts,
    st.integers(min_value=1, max_value=5),
    st.sampled_from([ENGINE, "d8.media_buyer@1", "someone"]),
    st.booleans(),
    st.booleans(),
    st.booleans(),
    st.booleans(),
)
def test_nothing_fuzzed_executes_outside_the_delegated_boundary(
    action_type: str,
    c: dict[str, Any],
    ctx: Context,
    level: int,
    ref: str,
    first_spend: bool,
    reserved: bool,
    policy_approval: bool,
    policy_denial: bool,
) -> None:
    is_routine = routine.routine_for(action_type, c, ctx)
    asked = GatewayRequest(
        action_type,
        "paid_media",
        "meta_ads",
        Requester("agent", ref, delegated=EngineDelegations().delegated(ref)),
    )
    facts = Facts(
        integration="connected",
        autonomy_level=level,
        routine=is_routine,
        first_spend=first_spend,
        budget_reserved=reserved,
        policy_approvals=(Reason("policy", "ceiling", "over a ceiling"),)
        if policy_approval
        else (),
        policy_denials=(Reason("policy", "forbidden", "never"),) if policy_denial else (),
    )
    verdict = evaluate(asked, facts)
    if verdict.decision != "allow":
        return
    action = ACTION_TYPES[action_type]
    # Only what the engine was delegated, from L4, never always-human.
    assert ref == ENGINE
    assert action_type in ("ads.pause", "ads.budget_change")
    assert level >= 4
    assert not action.always_human
    # L4 runs only what the rules call routine (checked independently).
    if level == 4:
        assert oracle(action_type, c, ctx)
    # At every level: no policy rule against it or asking a person, the hard budget held,
    # and never an agent's first spend on an account.
    assert not policy_approval
    assert not policy_denial
    if action.spends:
        assert reserved
        assert not first_spend


@settings(max_examples=300, deadline=None)
@given(changes, contexts, st.sampled_from(["ads.budget_change", "ads.pause"]))
def test_at_l4_anything_not_routine_waits_for_a_person(
    c: dict[str, Any], ctx: Context, action_type: str
) -> None:
    asked = GatewayRequest(
        action_type,
        "paid_media",
        "meta_ads",
        Requester("agent", ENGINE, delegated=EngineDelegations().delegated(ENGINE)),
    )
    is_routine = routine.routine_for(action_type, c, ctx)
    verdict = evaluate(
        asked,
        Facts(integration="connected", autonomy_level=4, routine=is_routine, budget_reserved=True),
    )
    assert verdict.decision == ("allow" if is_routine else "needs_approval")
    if not is_routine:
        assert "not_routine" in [r.code for r in verdict.reasons]
