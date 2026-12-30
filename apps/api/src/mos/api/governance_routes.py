"""Governance: pause switches, autonomy levels, policy rules, Action Gateway decisions and
approvals (backlog 2.4.1, 2.4.4, 2.2.4, part of 2.4.2 and 2.4.3)."""

from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api import waiting
from mos.api.deps import (
    BrandScope,
    Maker,
    RecentSignIn,
    brand_scope,
    ensure_brand_access,
    require,
)
from mos.community import replies
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import not_found
from mos.core.money import known_currency
from mos.creative import own_work, qa
from mos.creative.models import ChannelAdaptation, ContentBrief, MasterContent
from mos.governance import approvals, autonomy, demotion, policy, policy_store, service
from mos.governance.catalog import ACTION_TYPES, DEPARTMENTS
from mos.governance.models import ActionRequest, Approval, PolicySet
from mos.measurement.values import MetricValue
from mos.planning import strategy as strategies
from mos.planning.models import MarketingStrategy, MonthKit
from mos.promotion import service as promotion
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["governance"])
OrgRead = Annotated[OrgContext, Depends(require("org.read"))]
Govern = Annotated[OrgContext, Depends(require("governance.manage"))]
BrandRead = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
BrandDecide = Annotated[BrandScope, Depends(brand_scope("approvals.decide"))]

Department = Literal[DEPARTMENTS]  # type: ignore[valid-type]
Channel = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[a-z0-9_]+$")]
Key = Annotated[str, Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9_.:-]+$")]


# --- catalogue -----------------------------------------------------------------------------


class ActionTypeOut(BaseModel):
    key: str
    departments: list[str]
    permission: str
    public_facing: bool
    financial: bool
    spends: bool
    needs_integration: bool
    always_human: bool
    allow_from_level: int
    never_routine: bool


@router.get("/governance/action-types", response_model=list[ActionTypeOut])
async def list_action_types(ctx: OrgRead) -> list[ActionTypeOut]:
    return [
        ActionTypeOut(**{**vars(a), "departments": sorted(a.departments)})
        for a in ACTION_TYPES.values()
    ]


# --- pauses --------------------------------------------------------------------------------


class PauseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope_type: Literal["org", "brand", "department", "channel", "campaign"]
    brand_id: UUID | None = None
    scope_key: Key | None = Field(
        default=None, description="Department key, channel key or campaign id."
    )
    reason: str = Field(min_length=3, max_length=500)
    pause_platform: bool = Field(
        default=False,
        description="Also pause every active paid campaign in its scope on the ad platform "
        "(each an ads.pause asked by the pause itself, verified by read). Releasing the pause "
        "resumes none of them.",
    )

    @model_validator(mode="after")
    def _shape(self) -> "PauseIn":
        # (brand_id required?, scope_key required?); None = optional. Mirrors the DB check.
        brand_rule, key_rule = _PAUSE_SHAPES[self.scope_type]
        if brand_rule is not None and (self.brand_id is not None) != brand_rule:
            raise ValueError(f"{self.scope_type} pauses {_need(brand_rule)} brand_id")
        if (self.scope_key is not None) != key_rule:
            raise ValueError(f"{self.scope_type} pauses {_need(key_rule)} scope_key")
        if self.scope_type == "department" and self.scope_key not in DEPARTMENTS:
            raise ValueError(f"unknown department {self.scope_key!r}")
        return self


_PAUSE_SHAPES: dict[str, tuple[bool | None, bool]] = {
    "org": (False, False),
    "brand": (True, False),
    "department": (None, True),
    "channel": (None, True),
    "campaign": (True, True),
}


def _need(required: bool) -> str:
    return "need" if required else "take no"


class ReleaseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(default=None, max_length=500)


class PauseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    scope_type: str
    brand_id: UUID | None
    scope_key: str | None
    reason: str
    activated_by: UUID
    activated_at: datetime
    released_by: UUID | None
    released_at: datetime | None
    release_reason: str | None
    pause_platform: bool


class PausesOut(BaseModel):
    global_pause: bool = Field(description="The platform operator paused every organization.")
    pauses: list[PauseOut]


@router.get("/governance/pauses", response_model=PausesOut)
async def list_pauses(ctx: OrgRead, maker: Maker) -> PausesOut:
    async with tenant_session(ctx, maker) as session:
        # Someone limited to some brands sees the pauses of the whole organization and of
        # their brands, never those of brands they cannot open (reasons, who, when).
        visible = [
            p
            for p in await service.active_pauses(session)
            if ctx.brand_ids is None or p.brand_id is None or p.brand_id in ctx.brand_ids
        ]
        return PausesOut(
            global_pause=await service.global_pause(session) is not None,
            pauses=[PauseOut.model_validate(p) for p in visible],
        )


@router.post(
    "/governance/pauses",
    response_model=PauseOut,
    status_code=201,
    responses={200: {"model": PauseOut, "description": "The same pause was already active."}},
)
async def activate_pause(body: PauseIn, response: Response, ctx: Govern, maker: Maker) -> Any:
    # Pausing more is always safe, so brand-limited members may pause any scope; they may
    # name only brands they can access.
    if body.brand_id is not None:
        ensure_brand_access(ctx, body.brand_id)
    async with tenant_session(ctx, maker) as session:
        if body.brand_id is not None and await session.get(Brand, body.brand_id) is None:
            raise not_found("brand")
        switch, created = await service.pause(
            session,
            ctx,
            scope_type=body.scope_type,
            brand_id=body.brand_id,
            scope_key=body.scope_key,
            reason=body.reason,
            pause_platform=body.pause_platform,
        )
        if not created:
            response.status_code = 200
        return switch


class BreakGlassIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=500)
    pause_platform: bool = Field(
        default=False, description="Also pause every active paid campaign on the ad platforms."
    )


@router.post(
    "/governance/pauses/break-glass",
    response_model=PauseOut,
    status_code=201,
    responses={200: {"model": PauseOut, "description": "The organization was already paused."}},
)
async def break_glass(
    body: BreakGlassIn,
    response: Response,
    ctx: OrgRead,
    maker: Maker,
    sign_in: RecentSignIn,
) -> Any:
    """Emergency stop: any member of the organization pauses all of it, after confirming a
    recent second factor (checked once the pause is otherwise valid; refusing rolls it back).
    Releasing it needs `governance.manage`, as for any pause."""
    async with tenant_session(ctx, maker) as session:
        switch, created = await service.break_glass(session, ctx, body.reason, body.pause_platform)
        sign_in.require("governance.break_glass")
        if not created:
            response.status_code = 200
        return switch


@router.post("/governance/pauses/{pause_id}/release", response_model=PauseOut)
async def release_pause(
    pause_id: UUID, body: ReleaseIn, ctx: Govern, maker: Maker, sign_in: RecentSignIn
) -> Any:
    """Lets agents act again in the pause's scope, so it needs MFA step-up (checked once the
    release is otherwise valid; refusing rolls it back)."""
    async with tenant_session(ctx, maker) as session:
        released = await service.release(session, ctx, pause_id, body.reason)
        sign_in.require("governance.pause_release")
        return released


# --- autonomy ------------------------------------------------------------------------------


class AutonomyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    brand_id: UUID | None
    department: str | None
    channel: str | None
    action_type: str | None
    level: int
    reason: str | None
    set_by: UUID | None = Field(description="The person who set it; null when set by the system.")
    set_by_type: Literal["user", "system"] = Field(
        description="system: lowered automatically after an incident (AUTONOMY_POLICY.md §7)."
    )
    created_at: datetime


class AutonomyOverview(BaseModel):
    default_level: int = Field(description="Applies wherever no setting matches.")
    settings: list[AutonomyOut]


@router.get("/governance/autonomy", response_model=AutonomyOverview)
async def list_autonomy(ctx: OrgRead, maker: Maker) -> AutonomyOverview:
    async with tenant_session(ctx, maker) as session:
        settings = await service.current_autonomy(session)
        visible = [
            s for s in settings if ctx.brand_ids is None or s.brand_id in (None, *ctx.brand_ids)
        ]
        return AutonomyOverview(
            default_level=service.DEFAULT_LEVEL,
            settings=[AutonomyOut.model_validate(s) for s in visible],
        )


class DemotionChangeOut(BaseModel):
    department: str
    channel: str | None
    action_type: str
    before: int
    after: int
    setting_id: UUID


class DemotionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    brand_id: UUID
    trigger_kind: Literal[
        "policy_incident", "spend_discrepancy", "negative_outcomes", "integration_anomaly"
    ]
    trigger_ref: str = Field(description="The incident, as <entity>:<id>.")
    evidence: list[str]
    reason: str
    changes: list[DemotionChangeOut] = Field(
        description="One per place lowered; empty when every place was already at L1."
    )
    created_at: datetime


@router.get("/governance/autonomy/demotions", response_model=list[DemotionOut])
async def list_demotions(ctx: OrgRead, maker: Maker) -> list[DemotionOut]:
    """Automatic one-level demotions, newest first (at most 100): each incident, what it
    rests on and what it lowered (AUTONOMY_POLICY.md §7). Members limited to some brands
    see those brands' only."""
    async with tenant_session(ctx, maker) as session:
        rows = await demotion.recent(session, ctx.brand_ids)
        return [DemotionOut.model_validate(r) for r in rows]


class AutonomyScopeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level: int = Field(ge=1, le=5)
    brand_id: UUID | None = Field(default=None, description="Unset: every brand.")
    department: Key | None = Field(default=None, description="A department key.")
    channel: Channel | None = None
    action_type: Key | None = Field(default=None, description="An action type key.")

    def proposed(self) -> autonomy.Proposed:
        return autonomy.Proposed(
            self.level, self.brand_id, self.department, self.channel, self.action_type
        )


class AutonomyIn(AutonomyScopeIn):
    reason: str = Field(min_length=3, max_length=500)
    preview_hash: str | None = Field(
        default=None,
        description="From the preview. Required when the change raises any effective level.",
    )


class AutonomyChangeOut(BaseModel):
    brand_id: UUID | None = Field(description="Null: every brand without its own setting.")
    department: str
    channel: str | None = Field(description="Null: any channel without its own setting.")
    action_type: str
    before: int
    after: int
    before_behaviour: autonomy.Behaviour
    after_behaviour: autonomy.Behaviour
    unlocks: bool = Field(description="Agents may do more on their own than before.")


class AutonomyPreviewOut(BaseModel):
    current_level: int | None = Field(description="The level set at exactly this scope.")
    raises: bool = Field(description="Needs the preview acknowledged and MFA step-up.")
    changes: list[AutonomyChangeOut]
    preview_hash: str


class AutonomySetOut(BaseModel):
    setting: AutonomyOut
    changed: bool = Field(description="False: the scope already had this level.")
    preview: AutonomyPreviewOut


def _preview_out(found: service.AutonomyPreview) -> AutonomyPreviewOut:
    return AutonomyPreviewOut(
        current_level=found.current.level if found.current else None,
        raises=found.raises,
        changes=[
            AutonomyChangeOut(
                brand_id=c.brand_id,
                department=c.department,
                channel=c.channel,
                action_type=c.action_type,
                before=c.before,
                after=c.after,
                before_behaviour=c.before_behaviour,
                after_behaviour=c.after_behaviour,
                unlocks=c.unlocks,
            )
            for c in found.changes
        ],
        preview_hash=found.digest,
    )


Manage = Annotated[OrgContext, Depends(require("autonomy.manage"))]


class CriterionOut(BaseModel):
    key: Literal[
        "days_at_level",
        "override_rate",
        "qa_first_pass_rate",
        "policy_incidents",
        "publishing_success_rate",
    ]
    threshold: str = Field(description="AUTONOMY_POLICY.md §9, e.g. '< 5%'.")
    status: Literal["met", "not_met", "unavailable"] = Field(
        description="unavailable: its figure is missing, which is never a pass."
    )
    met: bool


class PromotionSuggestionOut(BaseModel):
    department: str
    channel: str | None
    level: int = Field(description="The lowest level over the department's action types here.")
    at_level_since: datetime
    days_at_level: int
    figures: dict[str, MetricValue] = Field(
        description="override_rate, qa_first_pass_rate, policy_incidents and"
        " publishing_success_rate over the last 30 days, computed in code (method"
        " promotion@1; the two rates of the KPI registry by its formulas)."
    )
    criteria: list[CriterionOut]
    eligible: bool = Field(description="A suggestion only: nothing is raised automatically.")
    suggested_level: int | None
    reasons: list[str] = Field(description="Why it is not eligible, in words.")


@router.get(
    "/governance/autonomy/promotion-suggestions", response_model=list[PromotionSuggestionOut]
)
async def promotion_suggestions(
    ctx: OrgRead, maker: Maker, brand_id: Annotated[UUID, Query()]
) -> list[PromotionSuggestionOut]:
    """For each department and channel where the brand's agents asked for something or
    wrote content in the last 30 days: the four §6 figures, the criteria and whether a
    level higher is suggested (AUTONOMY_POLICY.md §9). Readable by whoever can read the
    autonomy settings. Never applied and nothing is written: a person raises a level with
    the preview."""
    if ctx.brand_ids is not None and brand_id not in ctx.brand_ids:
        raise not_found("brand")
    async with tenant_session(ctx, maker) as session:
        if await session.get(Brand, brand_id) is None:
            raise not_found("brand")
        found = await promotion.suggestions(session, ctx.org_id, brand_id)
        return [
            PromotionSuggestionOut(
                department=f.department,
                channel=f.channel,
                level=f.level,
                at_level_since=f.at_level_since,
                days_at_level=f.days_at_level,
                figures=f.figures,
                criteria=[
                    CriterionOut(key=c.key, threshold=c.threshold, status=c.status, met=c.met)
                    for c in f.criteria
                ],
                eligible=f.eligible,
                suggested_level=f.suggested_level,
                reasons=f.reasons,
            )
            for f in found
        ]


@router.post("/governance/autonomy/preview", response_model=AutonomyPreviewOut)
async def preview_autonomy(body: AutonomyScopeIn, ctx: Manage, maker: Maker) -> AutonomyPreviewOut:
    """What setting this level would change, for the acknowledgement screen
    (AUTONOMY_POLICY.md §1). Changes nothing."""
    async with tenant_session(ctx, maker) as session:
        return _preview_out(await service.preview_autonomy(session, ctx, body.proposed()))


@router.put("/governance/autonomy", response_model=AutonomySetOut)
async def set_autonomy(
    body: AutonomyIn, ctx: Manage, maker: Maker, sign_in: RecentSignIn
) -> AutonomySetOut:
    """Sets the level for one scope. Lowering applies at once. A change that raises any
    effective level needs the current preview's ``preview_hash`` (409 otherwise) and a
    recent sign-in with a second factor (MFA step-up)."""
    async with tenant_session(ctx, maker) as session:
        setting, found = await service.set_autonomy(
            session,
            ctx,
            level=body.level,
            brand_id=body.brand_id,
            department=body.department,
            channel=body.channel,
            action_type=body.action_type,
            reason=body.reason,
            acknowledged=body.preview_hash,
        )
        changed = found.current is None or found.current.id != setting.id
        if changed and found.raises:
            # Raising rolls the change back.
            sign_in.require("governance.autonomy_raise")
        return AutonomySetOut(
            setting=AutonomyOut.model_validate(setting),
            changed=changed,
            preview=_preview_out(found),
        )


class AutonomyRemoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(default=None, max_length=500)
    preview_hash: str | None = Field(
        default=None,
        description="From the removal preview. Required when the removal raises any"
        " effective level.",
    )


class AutonomyRemovedOut(BaseModel):
    setting: AutonomyOut = Field(description="The setting taken away, now superseded.")
    preview: AutonomyPreviewOut


@router.post("/governance/autonomy/{setting_id}/removal-preview", response_model=AutonomyPreviewOut)
async def preview_autonomy_removal(
    setting_id: UUID, ctx: Manage, maker: Maker
) -> AutonomyPreviewOut:
    """What taking one setting away would change: the places it covers follow the broader
    settings again. Changes nothing."""
    async with tenant_session(ctx, maker) as session:
        return _preview_out(await service.preview_autonomy_removal(session, ctx, setting_id))


@router.post("/governance/autonomy/{setting_id}/remove", response_model=AutonomyRemovedOut)
async def remove_autonomy(
    setting_id: UUID,
    body: AutonomyRemoveIn,
    ctx: Manage,
    maker: Maker,
    sign_in: RecentSignIn,
) -> AutonomyRemovedOut:
    """Takes one setting away (kept in the history as superseded). A removal that raises
    any effective level needs the removal preview's ``preview_hash`` (409 otherwise) and a
    recent sign-in with a second factor (MFA step-up), as a raise does."""
    async with tenant_session(ctx, maker) as session:
        setting, found = await service.remove_autonomy(
            session, ctx, setting_id, reason=body.reason, acknowledged=body.preview_hash
        )
        if found.raises:
            # Raising rolls the removal back.
            sign_in.require("governance.autonomy_raise")
        return AutonomyRemovedOut(
            setting=AutonomyOut.model_validate(setting), preview=_preview_out(found)
        )


# --- policy rules --------------------------------------------------------------------------


class PolicyVersionOut(BaseModel):
    version: int
    note: str | None
    created_by: UUID
    created_at: datetime
    superseded_at: datetime | None
    rule_count: int


class PolicySetOut(PolicyVersionOut):
    rules: list[policy.Rule]


class PoliciesOut(BaseModel):
    current: PolicySetOut | None = Field(description="None until the first version is saved.")
    versions: list[PolicyVersionOut]
    can_change: bool = Field(
        description="Whether the caller may save a new version: governance.manage and "
        "access to every brand."
    )


class PolicyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rules: list[policy.Rule] = Field(max_length=policy.MAX_RULES)
    note: str | None = Field(default=None, max_length=500)
    expected_version: int | None = Field(
        default=None,
        ge=0,
        description="The version these rules were edited from (0 when there is none yet). "
        "If another version was saved since, 409 concurrent_change and nothing changes; "
        "saving the current rules again never conflicts.",
    )

    @model_validator(mode="after")
    def _valid_set(self) -> "PolicyIn":
        policy.RuleSet(rules=tuple(self.rules))  # unique ids
        # A made-up currency would make a cost rule match every cost (another currency
        # counts as above). Checked when saving only, so a stored version always loads.
        for rule in self.rules:
            if isinstance(rule.when, policy.CostAbove):
                known_currency(rule.when.currency)
        return self


def _policy_out(row: PolicySet) -> PolicySetOut:
    rules = policy.RuleSet.model_validate(row.rules).rules
    return PolicySetOut(
        version=row.version,
        note=row.note,
        created_by=row.created_by,
        created_at=row.created_at,
        superseded_at=row.superseded_at,
        rule_count=len(rules),
        rules=list(rules),
    )


@router.get("/governance/policies", response_model=PoliciesOut)
async def list_policies(ctx: OrgRead, maker: Maker) -> PoliciesOut:
    async with tenant_session(ctx, maker) as session:
        rows = await policy_store.history(session)
        current = next((r for r in rows if r.superseded_at is None), None)
        return PoliciesOut(
            current=_policy_out(current) if current else None,
            versions=[
                PolicyVersionOut(
                    version=r.version,
                    note=r.note,
                    created_by=r.created_by,
                    created_at=r.created_at,
                    superseded_at=r.superseded_at,
                    rule_count=len(r.rules.get("rules", [])),
                )
                for r in rows
            ],
            can_change=policy_store.can_change(ctx),
        )


@router.put(
    "/governance/policies",
    response_model=PolicySetOut,
    status_code=201,
    responses={200: {"model": PolicySetOut, "description": "The rules were already current."}},
)
async def save_policies(
    body: PolicyIn, response: Response, ctx: Govern, maker: Maker, sign_in: RecentSignIn
) -> Any:
    """Policy rules bound every agent action, so a new version needs a recent sign-in with a
    second factor (MFA step-up). Saving the current rules again changes nothing and needs
    none."""
    rules = policy.RuleSet(rules=tuple(body.rules))
    async with tenant_session(ctx, maker) as session:
        row, created = await policy_store.save(
            session, ctx, rules, body.note, body.expected_version
        )
        if created:
            # Raising rolls the new version back.
            sign_in.require("governance.policy_change")
        else:
            response.status_code = 200
        return _policy_out(row)


VersionNumber = Annotated[int, Path(ge=1, le=2_147_483_647)]


@router.get("/governance/policies/{version}", response_model=PolicySetOut)
async def get_policy_version(version: VersionNumber, ctx: OrgRead, maker: Maker) -> PolicySetOut:
    """One saved version, current or not, with its rules: what decisions that named it saw.
    404 when the organization has no such version."""
    async with tenant_session(ctx, maker) as session:
        row = await policy_store.version(session, version)
        if row is None:
            raise not_found("policy version")
        return _policy_out(row)


class RestoreIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(
        ge=0,
        description="The current version when the person chose to restore. If another "
        "version was saved since, 409 concurrent_change and nothing changes.",
    )
    note: str | None = Field(
        default=None, max_length=500, description='Defaults to "Restored version N".'
    )


@router.post(
    "/governance/policies/{version}/restore",
    response_model=PolicySetOut,
    status_code=201,
    responses={200: {"model": PolicySetOut, "description": "Those rules were already current."}},
)
async def restore_policy_version(
    version: VersionNumber,
    body: RestoreIn,
    response: Response,
    ctx: Govern,
    maker: Maker,
    sign_in: RecentSignIn,
) -> Any:
    """Saves an earlier version's rules as a new version; history is never rewritten. Like
    any new version it needs MFA step-up, and it is audited as ``governance.policy.changed``
    with ``restored_from``. 404 for an unknown version; 409 ``concurrent_change`` when
    another version was saved since ``expected_version``, or ``policy_version_unreadable``
    when the version's rules are in a format this release cannot read."""
    async with tenant_session(ctx, maker) as session:
        row, created = await policy_store.restore(
            session, ctx, version, body.expected_version, body.note
        )
        if created:
            # Raising rolls the new version back.
            sign_in.require("governance.policy_change")
        else:
            response.status_code = 200
        return _policy_out(row)


# --- decisions -----------------------------------------------------------------------------


class ReasonOut(BaseModel):
    step: str
    code: str
    message: str


class ActionRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    requester_type: str
    requester_ref: str
    department: str
    channel: str | None
    action_type: str
    target_ref: dict[str, Any]
    payload_hash: str
    idempotency_key: str
    estimated_cost_minor: int | None
    currency: str | None
    decision: str
    reasons: list[ReasonOut]
    autonomy_level: int | None
    policy_version: str
    policy_dry_run: list[ReasonOut] = Field(
        description="What dry-run policy rules would have done; never applied."
    )
    workflow_id: str | None
    task_id: str | None
    created_at: datetime


@router.get("/brands/{brand_id}/action-requests", response_model=list[ActionRequestOut])
async def list_action_requests(
    s: BrandRead,
    maker: Maker,
    decision: Literal["allow", "needs_approval", "deny"] | None = None,
    requester_type: Annotated[
        Literal["user", "agent", "pause", "budget"] | None,
        Query(description="Only requests of this kind of requester (the AI's: agent)."),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        query = (
            select(ActionRequest)
            .where(ActionRequest.brand_id == s.brand_id)
            .order_by(ActionRequest.created_at.desc(), ActionRequest.id.desc())
            .limit(limit)
        )
        if decision is not None:
            query = query.where(ActionRequest.decision == decision)
        if requester_type is not None:
            query = query.where(ActionRequest.requester_type == requester_type)
        return (await session.scalars(query)).all()


# --- approvals -----------------------------------------------------------------------------


class ApprovedActionOut(BaseModel):
    """What the approver is asked to approve: the request with its full content."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    requester_type: str
    requester_ref: str
    department: str
    channel: str | None
    action_type: str
    target_ref: dict[str, Any]
    payload: dict[str, Any]
    estimated_cost_minor: int | None
    currency: str | None
    reasons: list[ReasonOut]
    autonomy_level: int | None
    workflow_id: str | None
    task_id: str | None
    created_at: datetime


class ApprovalOutcomeOut(BaseModel):
    """What became of an approved request. ``done`` means the platform confirmed it;
    ``done_unverified`` means it was sent and not yet confirmed; ``waiting`` means it has
    not been carried out yet."""

    model_config = ConfigDict(from_attributes=True)
    state: Literal[approvals.OUTCOME_STATES]  # type: ignore[valid-type]
    finished_at: datetime | None
    platform_ref: str | None
    detail: str | None


class ApprovalOut(BaseModel):
    id: UUID
    status: Literal[approvals.VIEW_STATUSES] = Field(  # type: ignore[valid-type]
        description="A pending approval past expires_at shows as expired; it can no longer"
        " be decided."
    )
    required_permission: str
    payload_hash: str
    expires_at: datetime
    decided_by: UUID | None
    decided_at: datetime | None
    comment: str | None
    created_at: datetime
    low_risk: bool = Field(
        description="May be approved together with others: it moves no money and waits only"
        " because of the autonomy level. Decided in code (AUTONOMY_POLICY.md section 9)."
    )
    action_request: ApprovedActionOut
    outcome: ApprovalOutcomeOut | None = Field(
        default=None, description="For an approved request: what became of it. Null otherwise."
    )
    self_approved: bool = Field(
        default=False,
        description="Approved by the person who asked for it, which is allowed only when"
        " nobody else on the team could approve it (ADR-030).",
    )
    you_may_self_approve: bool = Field(
        default=False,
        description="Waiting, asked for by you, and nobody else who can see the brand may"
        " decide it: you may approve it yourself with self_approve (ADR-030). Checked in code.",
    )
    warning: str | None = Field(
        default=None,
        description="Waiting, but what it would do can no longer go ahead as asked (a"
        " WhatsApp reply to a customer who has since opted out or been suppressed).",
    )
    picture_version_id: UUID | None = Field(
        default=None,
        description="The first picture of what it would post (an asset version, shown as a"
        " thumbnail through its download link). Null when it posts no picture.",
    )


def _approval_out(
    row: Approval,
    request: ActionRequest,
    now: datetime,
    outcome: approvals.Outcome | None = None,
    *,
    you_may_self_approve: bool = False,
    warning: str | None = None,
) -> ApprovalOut:
    return ApprovalOut(
        warning=warning if approvals.effective_status(row, now) == "pending" else None,
        self_approved=approvals.self_approved(row, request),
        you_may_self_approve=you_may_self_approve
        and approvals.effective_status(row, now) == "pending",
        outcome=ApprovalOutcomeOut.model_validate(outcome)
        if outcome and row.status == "approved"
        else None,
        id=row.id,
        status=approvals.effective_status(row, now),
        required_permission=row.required_permission,
        payload_hash=row.payload_hash,
        expires_at=row.expires_at,
        decided_by=row.decided_by,
        decided_at=row.decided_at,
        comment=row.comment,
        created_at=row.created_at,
        low_risk=approvals.low_risk(request),
        action_request=ApprovedActionOut.model_validate(request),
        picture_version_id=approvals.picture_of(request.payload),
    )


@router.get("/brands/{brand_id}/approvals", response_model=list[ApprovalOut])
async def list_approvals(
    s: BrandRead,
    maker: Maker,
    status: Literal[approvals.VIEW_STATUSES] | None = None,  # type: ignore[valid-type]
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> list[ApprovalOut]:
    """Newest first, one page at a time; ``/approvals/count`` says how many there are."""
    now = datetime.now(UTC)
    async with tenant_session(s.ctx, maker) as session:
        query = (
            select(Approval, ActionRequest)
            .join(ActionRequest, ActionRequest.id == Approval.action_request_id)
            .where(Approval.brand_id == s.brand_id)
            .order_by(Approval.created_at.desc(), Approval.id.desc())
            .limit(limit)
            .offset(offset)
        )
        if status is not None:
            query = query.where(approvals.with_status(status, now))
        rows = (await session.execute(query)).all()
        found = await approvals.outcomes(
            session, [request.id for row, request in rows if row.status == "approved"]
        )
        # A reply refused before it went (W2-3) has no execution: it did not go, not "not yet".
        waiting = [i for i, o in found.items() if o.state == "waiting"]
        for request_id, gone in (await replies.unsent(session, waiting)).items():
            found[request_id] = approvals.Outcome("failed", gone.at, None, gone.reason)
        warnings = await replies.stopped_requests(
            session, [request.id for row, request in rows if row.status == "pending"]
        )
        alone = {
            row.id: await approvals.may_self_approve(session, s.ctx, row, request)
            for row, request in rows
            if row.status == "pending" and approvals.is_own(request, s.ctx.user_id)
        }
        return [
            _approval_out(
                row,
                request,
                now,
                found.get(request.id),
                you_may_self_approve=alone.get(row.id, False),
                warning=warnings.get(request.id),
            )
            for row, request in rows
        ]


class ApprovalCountOut(BaseModel):
    count: int


@router.get("/brands/{brand_id}/approvals/count", response_model=ApprovalCountOut)
async def count_approvals(
    s: BrandRead,
    maker: Maker,
    status: Literal[approvals.VIEW_STATUSES] | None = None,  # type: ignore[valid-type]
) -> ApprovalCountOut:
    """How many requests the list pages through, with the same filter."""
    query = (
        select(func.count())
        .select_from(Approval)
        .join(ActionRequest, ActionRequest.id == Approval.action_request_id)
        .where(Approval.brand_id == s.brand_id)
    )
    if status is not None:
        query = query.where(approvals.with_status(status, datetime.now(UTC)))
    async with tenant_session(s.ctx, maker) as session:
        return ApprovalCountOut(count=int(await session.scalar(query) or 0))


@router.get("/brands/{brand_id}/approvals/{approval_id}", response_model=ApprovalOut)
async def get_approval(approval_id: UUID, s: BrandRead, maker: Maker) -> ApprovalOut:
    async with tenant_session(s.ctx, maker) as session:
        found = (
            await session.execute(
                select(Approval, ActionRequest)
                .join(ActionRequest, ActionRequest.id == Approval.action_request_id)
                .where(Approval.id == approval_id, Approval.brand_id == s.brand_id)
            )
        ).first()
        if found is None:
            raise not_found("approval")
        alone = await approvals.may_self_approve(session, s.ctx, found[0], found[1])
        warned = await replies.stopped_requests(session, [found[1].id])
        return _approval_out(
            found[0],
            found[1],
            datetime.now(UTC),
            you_may_self_approve=alone,
            warning=warned.get(found[1].id),
        )


# --- Work that waits for a person's yes outside the Action Gateway -------------------------
#
# Briefs, main versions and channel versions (Studio), strategy versions and month plans are
# decided in their own workflows, not as gateway requests. Home, the top bar and Approvals
# list them with the requests, so "nothing needs you" is said only when nothing does.

WaitingKind = Literal["brief", "master_content", "channel_adaptation", "strategy", "month_kit"]
_WAITING_EACH = 100


class WaitingDecisionOut(BaseModel):
    kind: WaitingKind
    id: UUID
    title: str = Field(
        description="The brief's topic, the main version's headline (a channel version's"
        " main version), the strategy's title; empty for a month plan (see month)."
    )
    version: int | None
    channel: str | None
    format: str | None
    month: date | None = Field(description="A month plan's month.")
    brief_id: UUID | None
    master_content_id: UUID | None
    since: datetime = Field(description="When it was sent for review (or drafted).")
    yours: bool = Field(description="The caller wrote it or sent it on.")
    you_may_decide: bool = Field(
        description="The caller holds the permission that decides it and is not its writer,"
        " or is its writer under the one-person exception (ADR-030). Checked in code; the"
        " workflow checks again."
    )
    you_may_self_approve: bool = Field(
        description="Yours, and nobody else who can see the brand may approve it (ADR-030)."
    )


def _people_own(ctx: OrgContext, people: tuple[UUID | None, ...]) -> bool:
    return own_work.involved(ctx, people)


@router.get("/brands/{brand_id}/waiting-decisions", response_model=list[WaitingDecisionOut])
async def waiting_decisions(s: BrandRead, maker: Maker) -> list[WaitingDecisionOut]:
    """What waits for a person's decision in the Studio and in planning, newest first: briefs
    in review and main or channel versions in checks whose checks passed (so they can be
    approved now), strategy versions in review and month plans ready for approval. A strategy
    that a ready month plan approves is listed with the month plan only. Each says whether
    the caller may decide it: never their own work, except under ADR-030."""
    async with tenant_session(s.ctx, maker) as session:
        return await _waiting_decisions(session, s.ctx, s.brand_id)


async def _waiting_decisions(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID
) -> list[WaitingDecisionOut]:
    """``waiting_decisions`` in an open tenant session (also counted by ``waiting_count``)."""
    perms = ctx.permissions
    briefs = list(
        await session.scalars(
            select(ContentBrief)
            .where(ContentBrief.brand_id == brand_id, ContentBrief.status == "in_review")
            .order_by(ContentBrief.created_at.desc(), ContentBrief.id.desc())
            .limit(_WAITING_EACH)
        )
    )
    masters = list(
        await session.scalars(
            select(MasterContent)
            .where(MasterContent.brand_id == brand_id, MasterContent.status == "in_qa")
            .order_by(MasterContent.created_at.desc(), MasterContent.id.desc())
            .limit(_WAITING_EACH)
        )
    )
    adaptations = list(
        await session.scalars(
            select(ChannelAdaptation)
            .where(
                ChannelAdaptation.brand_id == brand_id,
                ChannelAdaptation.status == "in_qa",
            )
            .order_by(ChannelAdaptation.created_at.desc(), ChannelAdaptation.id.desc())
            .limit(_WAITING_EACH)
        )
    )
    kits = list(
        await session.scalars(
            select(MonthKit)
            .where(MonthKit.brand_id == brand_id, MonthKit.status == "ready")
            .order_by(MonthKit.created_at.desc())
            .limit(_WAITING_EACH)
        )
    )
    in_review = list(
        await session.scalars(
            select(MarketingStrategy)
            .where(
                MarketingStrategy.brand_id == brand_id,
                MarketingStrategy.status == "in_review",
            )
            .order_by(MarketingStrategy.created_at.desc())
            .limit(_WAITING_EACH)
        )
    )
    # Only what can be approved now: a version whose checks have not passed waits on its
    # writer, not on the approver.
    briefs = [b for b in briefs if await qa.passed(session, "content_brief", b.id)]
    masters = [m for m in masters if await qa.approvable(session, "master_content", m.id)]
    adaptations = [
        a for a in adaptations if await qa.approvable(session, "channel_adaptation", a.id)
    ]
    headlines = {m.id: m.headline for m in masters}
    missing = {a.master_content_id for a in adaptations} - set(headlines)
    if missing:
        rows = await session.execute(
            select(MasterContent.id, MasterContent.headline).where(
                MasterContent.brand_id == brand_id, MasterContent.id.in_(missing)
            )
        )
        headlines.update({i: h for i, h in rows.tuples()})

    content_people: list[tuple[UUID | None, ...]] = [
        (b.created_by_id, b.submitted_by_id) for b in briefs
    ]
    content_people += [(m.author_user_id, m.submitted_by_id) for m in masters]
    content_people += [(a.author_user_id, a.submitted_by_id) for a in adaptations]
    content_alone = (
        own_work.APPROVE in perms
        and any(_people_own(ctx, p) for p in content_people)
        and await own_work.may_approve_own(session, ctx, brand_id)
    )
    kit_strategies = {k.strategy_id for k in kits if k.strategy_id is not None}
    strategies_shown = [r for r in in_review if r.id not in kit_strategies]
    strategy_alone = (
        strategies.APPROVE in perms
        and any(_people_own(ctx, (r.created_by_id,)) for r in strategies_shown)
        and await strategies.nobody_else(session, ctx, brand_id)
    )
    kit_needs_strategy = set(kit_strategies & {r.id for r in in_review})

    out: list[WaitingDecisionOut] = []

    def content(
        kind: WaitingKind,
        row: ContentBrief | MasterContent | ChannelAdaptation,
        people: tuple[UUID | None, ...],
        waiting: str,
        title: str,
        **extra: Any,
    ) -> None:
        mine = _people_own(ctx, people)
        alone = own_work.may_self_approve(
            ctx, alone=content_alone, status=row.status, waiting=waiting, people=people
        )
        out.append(
            WaitingDecisionOut(
                kind=kind,
                id=row.id,
                title=title,
                version=row.version,
                since=row.submitted_at or row.created_at,
                yours=mine,
                you_may_decide=own_work.APPROVE in perms and (not mine or alone),
                you_may_self_approve=alone,
                month=None,
                **extra,
            )
        )

    for b in briefs:
        content(
            "brief",
            b,
            (b.created_by_id, b.submitted_by_id),
            "in_review",
            b.topic,
            channel=b.channel,
            format=b.format,
            brief_id=b.id,
            master_content_id=None,
        )
    for m in masters:
        content(
            "master_content",
            m,
            (m.author_user_id, m.submitted_by_id),
            "in_qa",
            m.headline,
            channel=None,
            format=None,
            brief_id=m.brief_id,
            master_content_id=m.id,
        )
    for a in adaptations:
        content(
            "channel_adaptation",
            a,
            (a.author_user_id, a.submitted_by_id),
            "in_qa",
            headlines.get(a.master_content_id, ""),
            channel=a.channel,
            format=a.format,
            brief_id=a.brief_id,
            master_content_id=a.master_content_id,
        )
    for r in strategies_shown:
        mine = _people_own(ctx, (r.created_by_id,))
        alone = strategies.may_self_approve(ctx, r, alone=strategy_alone)
        out.append(
            WaitingDecisionOut(
                kind="strategy",
                id=r.id,
                title=r.title,
                version=r.version,
                channel=None,
                format=None,
                month=None,
                brief_id=None,
                master_content_id=None,
                since=r.submitted_at or r.created_at,
                yours=mine,
                you_may_decide=strategies.APPROVE in perms and (not mine or alone),
                you_may_self_approve=alone,
            )
        )
    for k in kits:
        # The AI drafted the month plan; approving it also approves its strategy in review.
        needs = {"planning.write"} | (
            {strategies.APPROVE} if k.strategy_id in kit_needs_strategy else set()
        )
        out.append(
            WaitingDecisionOut(
                kind="month_kit",
                id=k.id,
                title="",
                version=None,
                channel=None,
                format=None,
                month=k.month,
                brief_id=None,
                master_content_id=None,
                since=k.updated_at,
                yours=False,
                you_may_decide=ctx.actor_type == "user" and needs <= set(perms),
                you_may_self_approve=False,
            )
        )
    out.sort(key=lambda w: w.since, reverse=True)
    return out


class WaitingCountOut(BaseModel):
    """How much waits for the caller on a brand: the top bar's number, in one request."""

    decides: bool = Field(
        description="False when the caller may decide nothing here (no approvals.decide,"
        " claims.approve or content.approve) and no strategy, month plan or post by hand waits"
        " for them: the top bar shows no number. The counts are then 0."
    )
    approvals: int = Field(
        description="Waiting requests the caller may decide: their permission, not their own"
        " unless they may approve it themselves as the only approver (ADR-030). Counted among"
        f" the newest {waiting.WAITING_LIMIT} waiting requests (see full)."
    )
    statements: int = Field(description="Statements sent for approval the caller may decide.")
    drafts: int = Field(
        description="Studio drafts whose checks passed, strategies and month plans the caller"
        " may decide (as waiting-decisions says), and posts waiting to be put up by hand for"
        " someone who may post them."
    )
    changes: int = Field(
        description="Website changes in review whose checks passed and that the caller did not"
        " write, for someone who may approve content."
    )
    total: int
    full: bool = Field(
        description=f"{waiting.WAITING_LIMIT} waiting requests or more were read: there may be"
        " more than counted."
    )


@router.get("/brands/{brand_id}/waiting-count", response_model=WaitingCountOut)
async def waiting_count(s: BrandRead, maker: Maker) -> WaitingCountOut:
    """What waits for the caller on the brand, counted as Home counts its lists (approvals,
    statements, Studio and planning decisions, posts by hand, website changes), with the same
    rights and brand limits. Only counts, for the top bar: one request instead of one per list."""
    async with tenant_session(s.ctx, maker) as session:
        decisions = await _waiting_decisions(session, s.ctx, s.brand_id)
        found = await waiting.count(
            session,
            s.ctx,
            s.brand_id,
            [waiting.Decision(d.kind, d.you_may_decide) for d in decisions],
        )
    return WaitingCountOut(
        decides=found.decides,
        approvals=found.approvals,
        statements=found.statements,
        drafts=found.drafts,
        changes=found.changes,
        total=found.total,
        full=found.full,
    )


class ApproveTogetherIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approval_ids: list[UUID] = Field(
        min_length=1,
        max_length=approvals.BULK_MAX,
        description="Waiting low-risk approvals of this brand, each once.",
    )


@router.post("/brands/{brand_id}/approvals/approve-together", response_model=list[ApprovalOut])
async def approve_together(
    body: ApproveTogetherIn, s: BrandDecide, maker: Maker
) -> list[ApprovalOut]:
    """Approves several low-risk requests at once, all or none: one that moves money, that
    a policy rule or a budget holds, that expired or that the caller asked for refuses the
    whole call and is named in ``detail.approval_id``."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await approvals.approve_many(session, s.ctx, body.approval_ids, brand_id=s.brand_id)
        now = datetime.now(UTC)
        out = []
        for row in rows:
            request = await session.get(ActionRequest, row.action_request_id)
            assert request is not None  # noqa: S101 (foreign key)
            out.append(_approval_out(row, request, now))
        return out


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    comment: str | None = Field(
        default=None, max_length=1000, description="Required when rejecting."
    )
    self_approve: bool = Field(
        default=False,
        description="I asked for this myself and I'm the only one who can approve it. Only"
        " for approving your own request when nobody else on the team may decide it"
        " (ADR-030); recorded as self-approved.",
    )


@router.post("/brands/{brand_id}/approvals/{approval_id}/decision", response_model=ApprovalOut)
async def decide_approval(
    approval_id: UUID, body: DecisionIn, s: BrandRead, maker: Maker
) -> ApprovalOut:
    """Needs the request's permission (``approvals.decide``), except that the person who
    asked may always turn their own request down (withdraw it). 403
    ``requester_cannot_approve`` when you asked for it (``detail.only_approver`` says
    whether you may approve it yourself with ``self_approve``); 403
    ``other_approver_exists`` when you tick ``self_approve`` but someone else can decide."""
    async with tenant_session(s.ctx, maker) as session:
        row = await approvals.decide(
            session,
            s.ctx,
            approval_id,
            approve=body.decision == "approve",
            comment=body.comment,
            brand_id=s.brand_id,
            self_approve=body.self_approve,
        )
        request = await session.get(ActionRequest, row.action_request_id)
        assert request is not None  # noqa: S101 (foreign key)
        return _approval_out(row, request, datetime.now(UTC))
