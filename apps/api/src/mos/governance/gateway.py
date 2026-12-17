"""The Action Gateway decision (SECURITY_AND_GOVERNANCE.md §3), as a pure function.

``evaluate`` sees the request and the facts the service gathered (pause state, integration
state, resolved autonomy level, policy and budget results) and nothing else, so the whole
decision matrix is testable without a database. Steps run in order; the first deny wins.
Approval requirements collect along the way, and the result is ``needs_approval`` when any
step asked for one, otherwise ``allow``.
"""

from dataclasses import dataclass, field
from typing import Literal

from mos.governance.catalog import ACTION_TYPES

Decision = Literal["allow", "needs_approval", "deny"]
IntegrationState = Literal["connected", "not_connected", "token_expired", "scope_missing"]
# "pause": an active pause asking for a safety action itself (ref: the pause's id).
# "budget": a hard budget its spend reached, asking for a safety action itself (ref: the
# budget's id; backlog 7.5.2).
RequesterType = Literal["user", "agent", "pause", "budget"]
# Requesters that only stop things: safety actions alone, decided already.
STOPPERS: frozenset[str] = frozenset({"pause", "budget"})


@dataclass(frozen=True)
class Reason:
    step: str
    code: str
    message: str


@dataclass(frozen=True)
class Requester:
    type: RequesterType
    ref: str
    # People: their permission keys. Agents: the action types their definition delegates.
    permissions: frozenset[str] = frozenset()
    delegated: frozenset[str] = frozenset()


@dataclass(frozen=True)
class GatewayRequest:
    action_type: str
    department: str
    channel: str | None
    requester: Requester


@dataclass(frozen=True)
class Facts:
    # The platform operator suspended the organization (platform admin, backlog 1.7.1).
    suspended: bool = False
    # The broadest active pause covering the request (global, org, brand, ...), if any.
    paused_at: str | None = None
    integration: IntegrationState = "not_connected"
    autonomy_level: int = 1
    # Whether the action type's routine rule holds (AUTONOMY_POLICY.md §3), as checked by the
    # deterministic code of the module that submits it. Only calendar.revise_future has a
    # checked rule so far; for every other type L4 behaves like L3.
    routine: bool = False
    policy_version: str = "none"
    policy_denials: tuple[Reason, ...] = ()
    policy_approvals: tuple[Reason, ...] = ()
    # Whether the budget ledger can hold the worst-case cost (backlog 7.1.2): every enclosing
    # budget has room, or a soft one is passed with an approval (``budget_approvals``). When
    # it cannot, ``budget_denial`` says why (no budget in the currency, a hard budget full,
    # the most it can spend unstated).
    budget_reserved: bool = False
    budget_denial: Reason | None = None
    budget_approvals: tuple[Reason, ...] = ()
    # The product has never spent on the ad account the request names (no succeeded spend
    # there yet): an agent's first spend there waits for a person at every level
    # (AUTONOMY_POLICY.md §4).
    first_spend: bool = False
    # Refusals the submitting module's code decided from rules a person entered for the
    # target (a community that allows no AI-written replies, backlog 6.8.4). They refuse the
    # request whoever asks, at every level.
    refusals: tuple[Reason, ...] = ()


@dataclass(frozen=True)
class Verdict:
    decision: Decision
    reasons: tuple[Reason, ...] = field(default_factory=tuple)
    autonomy_level: int | None = None


def evaluate(request: GatewayRequest, facts: Facts) -> Verdict:
    agent = request.requester.type == "agent"
    level = facts.autonomy_level if agent else None
    approvals: list[Reason] = []

    def deny(step: str, code: str, message: str) -> Verdict:
        return Verdict("deny", (*approvals, Reason(step, code, message)), level)

    action = ACTION_TYPES.get(request.action_type)
    safety = action is not None and action.safety
    # 1. Pause: nothing runs in a suspended organization or under an active pause, whoever
    # asks, but a safety action, which only stops something.
    if facts.suspended and not safety:
        return deny(
            "pause", "organization_suspended", "the organization is suspended by the platform"
        )
    if facts.paused_at is not None and not safety:
        return deny("pause", "paused", f"actions are paused at {facts.paused_at} scope")

    if action is None:
        return deny("catalogue", "unknown_action_type", f"unknown action {request.action_type}")
    if request.department not in action.departments:
        return deny(
            "catalogue",
            "department_not_allowed",
            f"{request.department} cannot request {action.key}",
        )

    # 2. Integration state.
    if action.needs_integration and facts.integration != "connected":
        return deny(
            "integration",
            f"integration_{facts.integration}",
            f"the {request.channel or 'target'} integration is "
            + facts.integration.replace("_", " "),
        )

    # 3. Authority. A pause, or a hard budget its spend reached, asks only for safety actions.
    by_pause = request.requester.type in STOPPERS
    if by_pause:
        if not safety:
            who = request.requester.type
            return deny("authority", f"{who}_safety_only", f"a {who} asks only for safety actions")
    elif agent:
        if action.always_human:
            return deny("authority", "always_human", f"{action.key} is always done by a person")
        if action.key not in request.requester.delegated:
            return deny("authority", "not_delegated", f"{request.requester.ref} may not request it")
    elif action.permission not in request.requester.permissions:
        return deny("authority", "missing_permission", f"requires '{action.permission}'")

    # 3b. The target's own rules, checked in code by the module that submits the request.
    if facts.refusals:
        return Verdict("deny", (*approvals, *facts.refusals), level)

    # 4. Autonomy (agents only; a person acting directly is not delegating to AI).
    if agent:
        assert level is not None  # noqa: S101 (set for agents above)
        if level <= 1:
            return deny(
                "autonomy", "advisory_only", "L1 advisory: kept as a proposal, never executed"
            )
        if level == 2:
            approvals.append(
                Reason("autonomy", "prepare_only", "L2 assisted: a person must trigger it")
            )
        elif level == 3:
            approvals.append(
                Reason("autonomy", "approval_required", "L3: needs a named-role approval")
            )
        elif level < action.allow_from_level:
            approvals.append(
                Reason("autonomy", "level_too_low", f"{action.key} runs alone only at L5")
            )
        elif level == 4 and (action.never_routine or not facts.routine):
            approvals.append(
                Reason("autonomy", "not_routine", "L4 runs routine actions only; this is not")
            )
        elif action.routine_only and not facts.routine:
            approvals.append(
                Reason("autonomy", "not_routine", f"{action.key} runs alone only when routine")
            )
        if action.spends and facts.first_spend:
            approvals.append(
                Reason(
                    "autonomy",
                    "first_spend",
                    "the first spend on a new ad account or WhatsApp number is approved"
                    " by a person",
                )
            )

    # 5. Policy rules; a pause's (or a reached budget's) own safety action is its decision.
    if facts.policy_denials and not by_pause:
        return Verdict("deny", (*approvals, *facts.policy_denials), level)
    if not by_pause:
        approvals.extend(facts.policy_approvals)

    # 6. Budget: hard limits apply to everyone at every level.
    if action.spends:
        if not facts.budget_reserved:
            refused = facts.budget_denial or Reason(
                "budget", "budget_unavailable", "no budget reservation for this spend"
            )
            return Verdict("deny", (*approvals, refused), level)
        approvals.extend(facts.budget_approvals)

    if approvals:
        return Verdict("needs_approval", tuple(approvals), level)
    return Verdict("allow", (), level)
