"""Gateway service: gathers the facts, runs ``gateway.evaluate`` and records the decision.

Also owns pause switches and autonomy settings. Governance settings are changed only by
people with the right permission, never by agents (SECURITY_AND_GOVERNANCE.md §3).
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import and_, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.governance import approvals, policy, policy_store
from mos.governance.catalog import ACTION_TYPES, DEPARTMENTS
from mos.governance.gateway import (
    Facts,
    GatewayRequest,
    IntegrationState,
    Reason,
    Requester,
    evaluate,
)
from mos.governance.models import ActionRequest, AutonomySetting, PauseSwitch, PlatformPause

DEFAULT_LEVEL = 1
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
) -> tuple[PauseSwitch, bool]:
    """Activate a pause. Activating one that is already active returns it unchanged."""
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
        return existing, False
    switch = PauseSwitch(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        scope_type=scope_type,
        scope_key=scope_key,
        reason=reason,
        activated_by=ctx.user_id,
    )
    session.add(switch)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "governance.pause.activated",
        "pause_switch",
        switch.id,
        {"scope": scope_type, "brand_id": brand_id and str(brand_id), "key": scope_key},
    )
    return switch, True


async def release(
    session: AsyncSession, ctx: OrgContext, pause_id: UUID, reason: str | None
) -> PauseSwitch:
    if ctx.user_id is None:
        raise ProblemError(403, "forbidden", "only people change governance settings")
    switch = await session.get(PauseSwitch, pause_id, with_for_update=True)
    if switch is None:
        raise not_found("pause")
    # Members limited to some brands may release only those brands' pauses.
    if ctx.brand_ids is not None and switch.brand_id not in ctx.brand_ids:
        raise not_found("pause")
    if switch.released_at is not None:
        raise ProblemError(409, "already_released", "this pause was already released")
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
        {"scope": switch.scope_type, "reason": reason},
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


def _specificity(s: AutonomySetting) -> int:
    return sum(x is not None for x in (s.brand_id, s.department, s.channel, s.action_type))


async def resolve_autonomy(
    session: AsyncSession, brand_id: UUID, department: str, channel: str | None, action_type: str
) -> int:
    """AUTONOMY_POLICY.md §2: the most specific setting wins; for public-facing and
    financial actions the lowest matching level wins. Ties go to the lower level."""
    matches = list(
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
    if not matches:
        return DEFAULT_LEVEL
    action = ACTION_TYPES.get(action_type)
    if action is not None and action.sensitive:
        return min(s.level for s in matches)
    top = max(_specificity(s) for s in matches)
    return min(s.level for s in matches if _specificity(s) == top)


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
) -> AutonomySetting:
    """Record a new level for one scope and supersede the previous one. The HTTP API for
    this (with MFA step-up for raising a level) comes with backlog 2.4.3 and 1.2.8."""
    if ctx.user_id is None or "autonomy.manage" not in ctx.permissions:
        raise ProblemError(403, "forbidden", "requires 'autonomy.manage'")
    if not 1 <= level <= 5:
        raise ProblemError(422, "validation_failed", "level is 1 to 5")
    if department is not None and department not in DEPARTMENTS:
        raise ProblemError(422, "validation_failed", f"unknown department {department!r}")
    if action_type is not None and action_type not in ACTION_TYPES:
        raise ProblemError(422, "validation_failed", f"unknown action type {action_type!r}")
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"autonomy:{ctx.org_id}"},
    )
    previous = await session.scalar(
        select(AutonomySetting).where(
            AutonomySetting.superseded_at.is_(None),
            *(
                col.is_(None) if value is None else col == value
                for col, value in (
                    (AutonomySetting.brand_id, brand_id),
                    (AutonomySetting.department, department),
                    (AutonomySetting.channel, channel),
                    (AutonomySetting.action_type, action_type),
                )
            ),
        )
    )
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
        },
    )
    return setting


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
) -> Submitted:
    """Decide on one action request and record the decision with an audit event.

    The same idempotency key with the same content returns the first decision; with
    different content it is refused, so a retry can never smuggle in a changed action.
    ``needs_approval`` opens an approval in the same transaction.
    """
    if ctx.brand_ids is not None and req.brand_id not in ctx.brand_ids:
        raise not_found("brand")
    if (req.estimated_cost_minor is None) != (req.currency is None):
        raise ProblemError(422, "validation_failed", "a cost needs a currency and vice versa")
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
    action = ACTION_TYPES.get(req.action_type)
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
        policy_version=rules.version,
        policy_denials=rules.denials,
        policy_approvals=rules.approvals,
    )
    verdict = evaluate(
        GatewayRequest(req.action_type, req.department, req.channel, requester), facts
    )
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
    if verdict.decision == "needs_approval":
        await approvals.open_for(session, ctx, row)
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
        },
    )
    return Submitted(row, replayed=False)


def _reason(r: Reason) -> dict[str, str]:
    return {"step": r.step, "code": r.code, "message": r.message}
