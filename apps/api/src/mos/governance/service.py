"""Gateway service: gathers the facts, runs ``gateway.evaluate`` and records the decision.

Also owns pause switches and autonomy settings. Governance settings are changed only by
people with the right permission, never by agents (SECURITY_AND_GOVERNANCE.md §3).
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import and_, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.budget import exposure as spend
from mos.budget import ledger
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.governance import approvals, autonomy, budget_alerts, demotion, policy, policy_store
from mos.governance.catalog import ACTION_TYPES, DEPARTMENTS
from mos.governance.gateway import (
    Facts,
    GatewayRequest,
    IntegrationState,
    Reason,
    Requester,
    evaluate,
)
from mos.governance.models import (
    ActionExecution,
    ActionRequest,
    AutonomySetting,
    PauseSwitch,
    PlatformPause,
)
from mos.outbox import service as outbox

DEFAULT_LEVEL = autonomy.DEFAULT_LEVEL
# How long a spending action's hold lasts once it may run (allowed, or approved before its
# approval expires); not executed by then, it stops counting and the action is asked again.
HOLD_TTL = timedelta(hours=24)
# Broadest first: a request reports the broadest pause that covers it.
_SCOPE_ORDER = ("org", "brand", "department", "channel", "campaign")


# --- ports filled by later modules ---------------------------------------------------------


class Integrations(Protocol):
    """Connection state per channel (connector registry, backlog 2.5.1)."""

    async def state(
        self, session: AsyncSession, brand_id: UUID, channel: str | None, action_type: str
    ) -> IntegrationState: ...


class Delegations(Protocol):
    """Action types an agent definition may request (agent registry, backlog 2.3.1)."""

    def delegated(self, agent_ref: str) -> frozenset[str]: ...


class NoIntegrations:
    async def state(
        self, session: AsyncSession, brand_id: UUID, channel: str | None, action_type: str
    ) -> IntegrationState:
        return "not_connected"


class NoDelegations:
    def delegated(self, agent_ref: str) -> frozenset[str]:
        return frozenset()


def user_requester(ctx: OrgContext) -> Requester:
    if ctx.user_id is None:
        raise ValueError("a user requester needs a user id")
    return Requester("user", str(ctx.user_id), permissions=ctx.permissions)


# --- pauses --------------------------------------------------------------------------------


async def global_pause(session: AsyncSession) -> PlatformPause | None:
    return await session.scalar(
        select(PlatformPause)
        .where(PlatformPause.released_at.is_(None))
        .order_by(PlatformPause.activated_at)
        .limit(1)
    )


async def active_pauses(session: AsyncSession) -> list[PauseSwitch]:
    return list(
        await session.scalars(
            select(PauseSwitch)
            .where(PauseSwitch.released_at.is_(None))
            .order_by(PauseSwitch.activated_at, PauseSwitch.id)
        )
    )


async def suspended(session: AsyncSession, org_id: UUID) -> bool:
    """Whether the platform operator suspended the organization (platform admin)."""
    status: str | None = await session.scalar(
        text("SELECT status FROM organization WHERE id = :o"), {"o": org_id}
    )
    return status == "suspended"


async def covering_pause(
    session: AsyncSession,
    brand_id: UUID,
    department: str,
    channel: str | None,
    campaign: str | None,
) -> str | None:
    """The broadest scope at which this request is paused, or None."""
    if await global_pause(session) is not None:
        return "global"
    same_brand = or_(PauseSwitch.brand_id.is_(None), PauseSwitch.brand_id == brand_id)
    covers = [
        PauseSwitch.scope_type == "org",
        and_(PauseSwitch.scope_type == "brand", PauseSwitch.brand_id == brand_id),
        and_(
            PauseSwitch.scope_type == "department",
            PauseSwitch.scope_key == department,
            same_brand,
        ),
    ]
    if channel is not None:
        covers.append(
            and_(PauseSwitch.scope_type == "channel", PauseSwitch.scope_key == channel, same_brand)
        )
    if campaign is not None:
        covers.append(
            and_(
                PauseSwitch.scope_type == "campaign",
                PauseSwitch.scope_key == campaign,
                PauseSwitch.brand_id == brand_id,
            )
        )
    scopes = set(
        await session.scalars(
            select(PauseSwitch.scope_type).where(PauseSwitch.released_at.is_(None), or_(*covers))
        )
    )
    return next((s for s in _SCOPE_ORDER if s in scopes), None)


async def pause(
    session: AsyncSession,
    ctx: OrgContext,
    *,
    scope_type: str,
    brand_id: UUID | None,
    scope_key: str | None,
    reason: str,
    pause_platform: bool = False,
) -> tuple[PauseSwitch, bool]:
    """Activate a pause. Activating one that is already active returns it unchanged, except
    that asking to also pause the platform's campaigns turns that on for it."""
    if ctx.user_id is None:
        raise ProblemError(403, "forbidden", "only people change governance settings")
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"pause:{ctx.org_id}"},
    )
    existing = await session.scalar(
        select(PauseSwitch).where(
            PauseSwitch.released_at.is_(None),
            PauseSwitch.scope_type == scope_type,
            PauseSwitch.brand_id.is_(None)
            if brand_id is None
            else PauseSwitch.brand_id == brand_id,
            PauseSwitch.scope_key.is_(None)
            if scope_key is None
            else PauseSwitch.scope_key == scope_key,
        )
    )
    if existing is not None:
        if pause_platform and not existing.pause_platform:
            existing.pause_platform = True
            await session.flush()
            await _pause_event(session, ctx, existing, "governance.pause.platform_requested")
        return existing, False
    switch = PauseSwitch(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        scope_type=scope_type,
        scope_key=scope_key,
        reason=reason,
        activated_by=ctx.user_id,
        pause_platform=pause_platform,
    )
    session.add(switch)
    await session.flush()
    await _pause_event(session, ctx, switch, "governance.pause.activated")
    return switch, True


async def _pause_event(
    session: AsyncSession, ctx: OrgContext, switch: PauseSwitch, kind: str
) -> None:
    """Audited, and on the event stream: the relay starts ``CampaignPause`` for a pause that
    also pauses the platform's campaigns."""
    body: dict[str, Any] = {
        "scope": switch.scope_type,
        "brand_id": switch.brand_id and str(switch.brand_id),
        "key": switch.scope_key,
        "pause_platform": switch.pause_platform,
    }
    # The activity history says why it was paused; the event stream does not need the reason.
    audited = {**body, "reason": switch.reason}
    await audit.record(session, ctx, kind, "pause_switch", switch.id, audited)
    await outbox.emit(session, ctx, kind, "pause_switch", switch.id, body, brand_id=switch.brand_id)


async def break_glass(
    session: AsyncSession, ctx: OrgContext, reason: str, pause_platform: bool = False
) -> tuple[PauseSwitch, bool]:
    """The emergency stop: any member pauses the whole organization (the caller checks MFA
    step-up). Audited as its own action, so a review can tell it from an ordinary pause;
    using it again while the organization is paused returns that pause."""
    switch, created = await pause(
        session,
        ctx,
        scope_type="org",
        brand_id=None,
        scope_key=None,
        reason=reason,
        pause_platform=pause_platform,
    )
    await audit.record(
        session,
        ctx,
        "governance.break_glass",
        "pause_switch",
        switch.id,
        {"role": ctx.role, "created": created, "reason": reason},
    )
    return switch, created


async def _deletion_open(session: AsyncSession, org_id: UUID) -> bool:
    """Whether the organization has a deletion scheduled or being purged. data_rights sits
    above governance, so its table is read here by name (the statuses of ``deletion.OPEN``)."""
    found = await session.scalar(
        text(
            "SELECT 1 FROM org_deletion WHERE organization_id = :o"
            " AND status IN ('scheduled', 'purging')"
        ),
        {"o": org_id},
    )
    return found is not None


async def release(
    session: AsyncSession, ctx: OrgContext, pause_id: UUID, reason: str | None
) -> PauseSwitch:
    if ctx.user_id is None:
        raise ProblemError(403, "forbidden", "only people change governance settings")
    switch = await session.get(PauseSwitch, pause_id, with_for_update=True)
    if switch is None:
        raise not_found("pause")
    # Members limited to some brands may release only those brands' pauses. Every-brand
    # pauses are listed to them, so they hear why; other brands' pauses they never see.
    if ctx.brand_ids is not None and switch.brand_id is None:
        raise ProblemError(
            403,
            "all_brands_required",
            "only people with access to every brand can lift a pause on every brand",
        )
    if ctx.brand_ids is not None and switch.brand_id not in ctx.brand_ids:
        raise not_found("pause")
    if switch.released_at is not None:
        raise ProblemError(409, "already_released", "this pause was already released")
    if switch.scope_type == "org" and await _deletion_open(session, ctx.org_id):
        # Scheduling a deletion pauses the whole organization until the purge; only cancelling
        # the deletion (data_rights) ends that, so the pause cannot be lifted on its own.
        raise ProblemError(
            409, "deletion_pause", "cancel the organization's deletion before lifting this pause"
        )
    switch.released_at = datetime.now(UTC)
    switch.released_by = ctx.user_id
    switch.release_reason = reason
    await session.flush()
    await audit.record(
        session,
        ctx,
        "governance.pause.released",
        "pause_switch",
        switch.id,
        {
            "scope": switch.scope_type,
            "brand_id": switch.brand_id and str(switch.brand_id),
            "key": switch.scope_key,
            "reason": reason,
        },
    )
    # On the stream only: releasing a pause resumes nothing on its own.
    await outbox.emit(
        session,
        ctx,
        "governance.pause.released",
        "pause_switch",
        switch.id,
        {"scope": switch.scope_type, "pause_platform": switch.pause_platform},
        brand_id=switch.brand_id,
    )
    return switch


# --- autonomy ------------------------------------------------------------------------------


async def current_autonomy(session: AsyncSession) -> list[AutonomySetting]:
    return list(
        await session.scalars(
            select(AutonomySetting)
            .where(AutonomySetting.superseded_at.is_(None))
            .order_by(AutonomySetting.created_at, AutonomySetting.id)
        )
    )


async def resolve_autonomy(
    session: AsyncSession, brand_id: UUID, department: str, channel: str | None, action_type: str
) -> int:
    """AUTONOMY_POLICY.md §2 (``autonomy.pick``), over the settings that match."""
    found = list(
        await session.scalars(
            select(AutonomySetting).where(
                AutonomySetting.superseded_at.is_(None),
                or_(AutonomySetting.brand_id.is_(None), AutonomySetting.brand_id == brand_id),
                or_(
                    AutonomySetting.department.is_(None),
                    AutonomySetting.department == department,
                ),
                or_(AutonomySetting.channel.is_(None), AutonomySetting.channel == channel),
                or_(
                    AutonomySetting.action_type.is_(None),
                    AutonomySetting.action_type == action_type,
                ),
            )
        )
    )
    return autonomy.pick(
        [s for s in found if autonomy.on_channel(s.channel, action_type)], action_type
    )


@dataclass(frozen=True)
class AutonomyPreview:
    proposed: autonomy.Proposed
    # The setting at exactly this scope today, if any.
    current: AutonomySetting | None
    changes: list[autonomy.Change]
    digest: str

    @property
    def raises(self) -> bool:
        return any(c.raises for c in self.changes)


def _check_change(ctx: OrgContext, proposed: autonomy.Proposed) -> None:
    if ctx.user_id is None or "autonomy.manage" not in ctx.permissions:
        raise ProblemError(403, "forbidden", "requires 'autonomy.manage'")
    if ctx.brand_ids is not None and proposed.brand_id is not None:
        # Members limited to some brands change only those brands' levels.
        if proposed.brand_id not in ctx.brand_ids:
            raise ProblemError(
                403, "exceeds_own_brands", "you can only set levels for the brands you work on"
            )
    elif ctx.brand_ids is not None:
        raise ProblemError(
            403,
            "all_brands_required",
            "only people with access to every brand can set these levels",
        )
    if not 1 <= proposed.level <= 5:
        raise ProblemError(422, "validation_failed", "level is 1 to 5")
    if proposed.department is not None and proposed.department not in DEPARTMENTS:
        raise ProblemError(422, "validation_failed", f"unknown department {proposed.department!r}")
    if proposed.action_type is not None and proposed.action_type not in ACTION_TYPES:
        raise ProblemError(
            422, "validation_failed", f"unknown action type {proposed.action_type!r}"
        )


async def _lock_autonomy(session: AsyncSession, ctx: OrgContext) -> None:
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"autonomy:{ctx.org_id}"},
    )


async def preview_autonomy(
    session: AsyncSession, ctx: OrgContext, proposed: autonomy.Proposed
) -> AutonomyPreview:
    """What a change would do: every place whose effective level moves, and the digest a
    person acknowledges before raising (AUTONOMY_POLICY.md §1)."""
    _check_change(ctx, proposed)
    settings = await current_autonomy(session)
    changes = autonomy.preview(settings, proposed)
    current = next((s for s in settings if proposed.same_scope(s)), None)
    return AutonomyPreview(proposed, current, changes, autonomy.digest(proposed, changes))


async def set_autonomy(
    session: AsyncSession,
    ctx: OrgContext,
    *,
    level: int,
    brand_id: UUID | None = None,
    department: str | None = None,
    channel: str | None = None,
    action_type: str | None = None,
    reason: str | None = None,
    acknowledged: str | None = None,
) -> tuple[AutonomySetting, AutonomyPreview]:
    """Record a new level for one scope and supersede the previous one. A change that
    raises any effective level must carry the digest of its preview (``acknowledged``), so
    the person saw exactly what it unlocks; the API also asks for MFA step-up then.
    Setting the level a scope already has changes nothing."""
    proposed = autonomy.Proposed(level, brand_id, department, channel, action_type)
    _check_change(ctx, proposed)
    await _lock_autonomy(session, ctx)
    found = await preview_autonomy(session, ctx, proposed)
    previous = found.current
    if previous is not None and previous.level == level:
        return previous, found
    if found.raises and acknowledged != found.digest:
        raise ProblemError(
            409,
            "acknowledgement_required" if acknowledged is None else "preview_outdated",
            "raising autonomy needs the current preview acknowledged",
            {"preview_hash": found.digest, "changes": len(found.changes)},
        )
    assert ctx.user_id is not None  # noqa: S101 (checked above)
    if previous is not None:
        previous.superseded_at = datetime.now(UTC)
    setting = AutonomySetting(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        department=department,
        channel=channel,
        action_type=action_type,
        level=level,
        reason=reason,
        set_by=ctx.user_id,
    )
    session.add(setting)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "governance.autonomy.set",
        "autonomy_setting",
        setting.id,
        {
            "level": level,
            "previous": previous.level if previous else None,
            "scope": {
                "brand_id": brand_id and str(brand_id),
                "department": department,
                "channel": channel,
                "action_type": action_type,
            },
            "raises": found.raises,
            "unlocks": sum(c.unlocks for c in found.changes),
            "changes": len(found.changes),
            "acknowledged": acknowledged if found.raises else None,
            "reason": reason,
        },
    )
    return setting, found


async def _removable(
    session: AsyncSession, ctx: OrgContext, setting_id: UUID
) -> tuple[AutonomySetting, list[AutonomySetting]]:
    """The current setting ``setting_id`` and all current settings, for its removal."""
    settings = await current_autonomy(session)
    found = next((s for s in settings if s.id == setting_id), None)
    if found is None or (ctx.brand_ids is not None and found.brand_id not in ctx.brand_ids):
        raise not_found("autonomy setting")
    # Who may change this scope's level may take it away (checked at its own level).
    _check_change(
        ctx,
        autonomy.Proposed(
            found.level, found.brand_id, found.department, found.channel, found.action_type
        ),
    )
    return found, settings


async def preview_autonomy_removal(
    session: AsyncSession, ctx: OrgContext, setting_id: UUID
) -> AutonomyPreview:
    """What taking one setting away would do: the places it covers fall back on the broader
    settings, which may be higher (then it is acknowledged like a raise)."""
    found, settings = await _removable(session, ctx, setting_id)
    proposed = autonomy.removal(found)
    changes = autonomy.preview_removal(settings, found)
    return AutonomyPreview(proposed, found, changes, autonomy.digest(proposed, changes))


async def remove_autonomy(
    session: AsyncSession,
    ctx: OrgContext,
    setting_id: UUID,
    *,
    reason: str | None = None,
    acknowledged: str | None = None,
) -> tuple[AutonomySetting, AutonomyPreview]:
    """Take one setting away (it is superseded, and kept for the history): the places it
    covered follow the broader settings again. A removal that raises any effective level
    needs its preview's digest, and the API asks for MFA step-up, as for a raise."""
    await _lock_autonomy(session, ctx)
    found = await preview_autonomy_removal(session, ctx, setting_id)
    setting = found.current
    assert setting is not None  # noqa: S101 (found above)
    if found.raises and acknowledged != found.digest:
        raise ProblemError(
            409,
            "acknowledgement_required" if acknowledged is None else "preview_outdated",
            "a removal that raises autonomy needs the current preview acknowledged",
            {"preview_hash": found.digest, "changes": len(found.changes)},
        )
    setting.superseded_at = datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "governance.autonomy.removed",
        "autonomy_setting",
        setting.id,
        {
            "level": setting.level,
            "scope": {
                "brand_id": setting.brand_id and str(setting.brand_id),
                "department": setting.department,
                "channel": setting.channel,
                "action_type": setting.action_type,
            },
            "raises": found.raises,
            "unlocks": sum(c.unlocks for c in found.changes),
            "changes": len(found.changes),
            "acknowledged": acknowledged if found.raises else None,
            "reason": reason,
        },
    )
    return setting, found


# --- action requests -----------------------------------------------------------------------


@dataclass(frozen=True)
class ActionRequestIn:
    brand_id: UUID
    action_type: str
    department: str
    idempotency_key: str
    payload: Mapping[str, Any]
    channel: str | None = None
    target_ref: Mapping[str, Any] | None = None
    estimated_cost_minor: int | None = None
    currency: str | None = None
    workflow_id: str | None = None
    task_id: str | None = None


@dataclass(frozen=True)
class Submitted:
    request: ActionRequest
    replayed: bool


def payload_hash(req: ActionRequestIn) -> str:
    """Hash of everything the decision is about. An approval is bound to it, and a caller
    executing a decided request passes the hash of the content it holds now
    (``approvals.authorize``)."""
    body = {
        "brand_id": str(req.brand_id),
        "action_type": req.action_type,
        "department": req.department,
        "channel": req.channel,
        "target_ref": dict(req.target_ref or {}),
        "payload": dict(req.payload),
        "estimated_cost_minor": req.estimated_cost_minor,
        "currency": req.currency,
    }
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


async def submit(
    session: AsyncSession,
    ctx: OrgContext,
    req: ActionRequestIn,
    requester: Requester,
    *,
    integrations: Integrations | None = None,
    delegations: Delegations | None = None,
    routine: bool = False,
    refusals: tuple[Reason, ...] = (),
    open_approval: bool = True,
) -> Submitted:
    """Decide on one action request and record the decision with an audit event.

    The same idempotency key with the same content returns the first decision; with
    different content it is refused, so a retry can never smuggle in a changed action.
    ``needs_approval`` opens an approval in the same transaction, unless ``open_approval`` is
    False because the calling module keeps the request as its own reviewable proposal (an
    agent's calendar change waits on the entry, AUTONOMY_POLICY.md §8).

    ``routine`` is the action type's routine rule (AUTONOMY_POLICY.md §3) as the calling
    module checked it in code; it only matters for agents at L4 and above. ``refusals`` are
    the module's own refusals from the target's rules (``Facts.refusals``): they deny it.
    """
    if ctx.brand_ids is not None and req.brand_id not in ctx.brand_ids:
        raise not_found("brand")
    if (req.estimated_cost_minor is None) != (req.currency is None):
        raise ProblemError(422, "validation_failed", "a cost needs a currency and vice versa")
    action = ACTION_TYPES.get(req.action_type)
    exposure, unreadable = None, None
    if action is not None and action.spends:
        # The estimated cost of a spend is the most it can cost (backlog 7.1.2).
        try:
            exposure = spend.parse(req.payload)
        except spend.UnreadableSpendError as exc:
            unreadable = str(exc)
        if exposure is not None:
            most = (exposure.total_minor, exposure.currency)
            if req.estimated_cost_minor is None:
                req = replace(req, estimated_cost_minor=most[0], currency=most[1])
            elif (req.estimated_cost_minor, req.currency) != most:
                raise ProblemError(
                    422,
                    "validation_failed",
                    "a spend's estimated cost is the most it can cost (spend.total_minor)",
                )
    digest = payload_hash(req)
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"action:{ctx.org_id}:{req.idempotency_key}"},
    )
    existing = await session.scalar(
        select(ActionRequest).where(ActionRequest.idempotency_key == req.idempotency_key)
    )
    if existing is not None:
        if existing.payload_hash != digest:
            raise ProblemError(
                409, "idempotency_conflict", "this idempotency key was used for another action"
            )
        return Submitted(existing, replayed=True)

    if requester.type == "agent":
        requester = Requester(
            "agent",
            requester.ref,
            delegated=(delegations or NoDelegations()).delegated(requester.ref),
        )
    campaign = (req.target_ref or {}).get("campaign_id")
    rules = await policy_store.outcome_for(
        session,
        policy.Subject(
            brand_id=req.brand_id,
            action_type=req.action_type,
            department=req.department,
            channel=req.channel,
            payload=req.payload,
            estimated_cost_minor=req.estimated_cost_minor,
            currency=req.currency,
            at=datetime.now(UTC),
        ),
    )
    facts = Facts(
        suspended=await suspended(session, ctx.org_id),
        paused_at=await covering_pause(
            session, req.brand_id, req.department, req.channel, campaign and str(campaign)
        ),
        integration=(
            await (integrations or NoIntegrations()).state(
                session, req.brand_id, req.channel, req.action_type
            )
            if action is not None and action.needs_integration
            else "not_connected"
        ),
        autonomy_level=await resolve_autonomy(
            session, req.brand_id, req.department, req.channel, req.action_type
        ),
        routine=routine,
        refusals=refusals,
        policy_version=rules.version,
        policy_denials=rules.denials,
        policy_approvals=rules.approvals,
    )
    if requester.type == "agent" and action is not None and action.spends:
        facts = replace(facts, first_spend=await first_spend(session, req))
    asked = GatewayRequest(req.action_type, req.department, req.channel, requester)
    plan: ledger.Plan | None = None
    # The budget step comes last: reserve only for a request every other step lets by.
    spends = action is not None and action.spends
    if spends and evaluate(asked, replace(facts, budget_reserved=True)).decision != "deny":
        facts, plan = await _budget_facts(session, req, facts, exposure, unreadable, campaign)
    verdict = evaluate(asked, facts)
    row = ActionRequest(
        organization_id=ctx.org_id,
        brand_id=req.brand_id,
        requester_type=requester.type,
        requester_ref=requester.ref,
        department=req.department,
        channel=req.channel,
        action_type=req.action_type,
        target_ref=dict(req.target_ref or {}),
        payload=dict(req.payload),
        payload_hash=digest,
        estimated_cost_minor=req.estimated_cost_minor,
        currency=req.currency,
        idempotency_key=req.idempotency_key,
        decision=verdict.decision,
        reasons=[_reason(r) for r in verdict.reasons],
        autonomy_level=verdict.autonomy_level,
        policy_version=facts.policy_version,
        policy_dry_run=[_reason(r) for r in rules.dry_run],
        workflow_id=req.workflow_id,
        task_id=req.task_id,
    )
    session.add(row)
    await session.flush()
    if verdict.decision == "needs_approval" and open_approval:
        await approvals.open_for(session, ctx, row)
    if plan is not None and verdict.decision != "deny":
        waits = approvals.APPROVAL_TTL if verdict.decision == "needs_approval" else timedelta(0)
        held = await ledger.hold(session, ctx, row.id, plan, datetime.now(UTC) + waits + HOLD_TTL)
        # Half, four fifths or all of a budget now used: its managers are told once.
        await budget_alerts.after_use(session, ctx, {h.budget_id for h in held})
    else:
        held = []
    await audit.record(
        session,
        ctx,
        "governance.action.decided",
        "action_request",
        row.id,
        {
            "action_type": req.action_type,
            "decision": verdict.decision,
            "codes": [r.code for r in verdict.reasons],
            "requester": f"{requester.type}:{requester.ref}",
            "policy_version": rules.version,
            "dry_run": [r.code for r in rules.dry_run],
            "routine": routine,
            **(
                {
                    "held": [
                        {
                            "budget_id": str(h.budget_id),
                            "window_start": h.window_start.isoformat(),
                            "amount_minor": h.amount_minor,
                            "currency": h.currency,
                        }
                        for h in held
                    ]
                }
                if held
                else {}
            ),
        },
    )
    if (
        requester.type == "agent"
        and verdict.decision == "deny"
        and verdict.reasons[-1].step == "policy"
    ):
        # A policy incident (AUTONOMY_POLICY.md §7): the agent asked for what a deny rule
        # forbids. Autonomy there drops one level, once for this request.
        rules_hit = ", ".join(r.code for r in verdict.reasons if r.step == "policy")
        await demotion.demote(
            session,
            ctx.org_id,
            req.brand_id,
            demotion.Trigger(
                "policy_incident",
                f"action_request:{row.id}",
                f"{requester.ref} asked for {req.action_type}, which policy denies ({rules_hit})",
            ),
            [demotion.Place(req.department, req.channel, req.action_type)],
        )
    return Submitted(row, replayed=False)


async def first_spend(session: AsyncSession, req: ActionRequestIn) -> bool:
    """Whether the product has never spent on the account the request names: no spending
    ``ads.*`` action has succeeded on the ad account yet, or no ``whatsapp.broadcast`` on
    the WhatsApp number (backlog 6.6.2: the first broadcast on a new number always needs a
    person). A request that names no account counts as a first spend."""
    if req.action_type.startswith("ads."):
        spending = [k for k, a in ACTION_TYPES.items() if a.spends and k.startswith("ads.")]
    elif req.action_type == "whatsapp.broadcast":
        spending = ["whatsapp.broadcast"]
    else:
        return False
    named = (req.target_ref or {}).get("integration_account_id")
    if not isinstance(named, str) or not named:
        return True
    found = await session.scalar(
        select(ActionExecution.id)
        .join(ActionRequest, ActionRequest.id == ActionExecution.action_request_id)
        .where(
            ActionRequest.action_type.in_(spending),
            ActionRequest.target_ref["integration_account_id"].astext == named,
            ActionExecution.status == "succeeded",
        )
        .limit(1)
    )
    return found is None


async def _budget_facts(
    session: AsyncSession,
    req: ActionRequestIn,
    facts: Facts,
    exposure: spend.Exposure | None,
    unreadable: str | None,
    campaign: object,
) -> tuple[Facts, ledger.Plan | None]:
    if exposure is None:
        return replace(
            facts,
            budget_denial=Reason("budget", "spend_unknown", unreadable or "no spend stated"),
        ), None
    try:
        campaign_id = UUID(str(campaign)) if campaign else None
    except ValueError:
        campaign_id = None
    named = req.payload.get("campaign_ref")
    if exposure.replaces_from is not None and not (
        isinstance(named, str) and 0 < len(named) <= 300
    ):
        return replace(
            facts,
            budget_denial=Reason(
                "budget",
                "spend_unknown",
                "a spend that replaces a campaign's earlier reservations names the campaign",
            ),
        ), None
    plan = await ledger.check(
        session,
        brand_id=req.brand_id,
        channel=req.channel,
        campaign_id=campaign_id,
        exposure=exposure,
        # A change to a campaign names it; a new one is named once the platform made it.
        campaign_ref=named if isinstance(named, str) and 0 < len(named) <= 300 else None,
    )
    if plan.refusal is not None:
        return replace(
            facts,
            budget_denial=Reason("budget", plan.refusal.code, plan.refusal.message),
        ), None
    soft = tuple(
        Reason("budget", "over_soft_budget", f"passes soft budget {b} and needs an approval")
        for b in plan.over_soft
    )
    return replace(facts, budget_reserved=True, budget_approvals=soft), plan


def _reason(r: Reason) -> dict[str, str]:
    return {"step": r.step, "code": r.code, "message": r.message}
