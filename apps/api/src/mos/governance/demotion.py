"""Automatic one-level demotion (AUTONOMY_POLICY.md §7, backlog 8.4.2).

An incident lowers the effective autonomy level by exactly one at each place it concerns:
one brand, department, channel and action type. Deterministic code decides it; no model
is asked (CLAUDE.md constraint 3). The modules that see the incidents call ``demote`` in
the transaction that records them:

- ``policy_incident``: an agent asked for an action that an active deny rule of the
  organization's policy refuses (gateway step 5). The gateway kept it from running; the
  agent still tried something the organization forbids. (``governance.service.submit``.)
- ``spend_discrepancy``: a day's spend on an ad account went past the organization's
  alert threshold (``mos.ads.spend_checks``, backlog 7.5.1).
- ``negative_outcomes``: the second verified negative outcome in a row of decisions of the
  same action type that an agent asked for and that ran without a person
  (``mos.ads.outcomes``, backlog 7.4.3).
- ``integration_anomaly``: an integration's sign-in expired (``mos.integrations``).

Each place gets a setting at its full scope (brand, department, channel, action type) one
level below what resolves there today, recorded as set by ``system`` with the reason. A
full-scope setting is the most specific there is, so the place resolves to exactly that
level. Nothing ever rises: the change is checked with ``autonomy.preview`` first, and a
place where one level down would raise any other place is lowered further until it does
not (only possible where the channel is unset). L1 is the floor: a place at L1 stays.

Each incident demotes once: ``autonomy_demotion`` is unique per trigger, so a repeated call
(a retried activity, an event delivered twice) changes nothing. Owners are told through
the organization's event stream (``governance.autonomy.demoted``) and the audit log.
Promotion is never automatic (§6).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.governance import autonomy
from mos.governance.catalog import ACTION_TYPES
from mos.governance.models import DEMOTION_TRIGGERS, AutonomyDemotion, AutonomySetting
from mos.outbox import service as outbox

DEMOTED: Final = "governance.autonomy.demoted"
FLOOR: Final = 1


@dataclass(frozen=True)
class Place:
    department: str
    channel: str | None
    action_type: str


@dataclass(frozen=True)
class Trigger:
    kind: str
    # ``<entity>:<id>`` of the record that is the incident.
    ref: str
    reason: str
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True)
class Step:
    place: Place
    before: int
    after: int


def places(action_types: Iterable[str], channel: str | None) -> list[Place]:
    """Every department that may request each action type, on one channel. Always-human
    actions are left out: no level lets an agent ask for them."""
    out: list[Place] = []
    for key in sorted(set(action_types)):
        action = ACTION_TYPES.get(key)
        if action is None or action.always_human:
            continue
        out.extend(Place(d, channel, key) for d in sorted(action.departments))
    return out


def plan(
    settings: Sequence[autonomy.Setting], brand_id: UUID, wanted: Iterable[Place]
) -> tuple[list[Step], list[autonomy.Setting]]:
    """The steps down and the settings after them, as pure code over the current settings.
    Each step lowers its place by one (more only where one would raise another place);
    nothing anywhere rises."""
    current: list[autonomy.Setting] = list(settings)
    steps = []
    for place in sorted(set(wanted), key=lambda p: (p.department, p.channel or "", p.action_type)):
        action = ACTION_TYPES.get(place.action_type)
        if action is None or action.always_human or place.department not in action.departments:
            continue  # no agent request ever resolves autonomy there
        before = autonomy.resolve(
            current, brand_id, place.department, place.channel, place.action_type
        )
        level = before - 1
        while level >= FLOOR:
            proposed = autonomy.Proposed(
                level, brand_id, place.department, place.channel, place.action_type
            )
            if not any(c.raises for c in autonomy.preview(current, proposed)):
                break
            level -= 1
        if level < FLOOR:
            continue
        current = [s for s in current if not proposed.same_scope(s)]
        current.append(proposed)
        steps.append(Step(place, before, level))
    return steps, current


async def handled(session: AsyncSession, kind: str, ref: str) -> bool:
    found = await session.scalar(
        select(AutonomyDemotion.id).where(
            AutonomyDemotion.trigger_kind == kind, AutonomyDemotion.trigger_ref == ref
        )
    )
    return found is not None


async def demote(
    session: AsyncSession,
    org_id: UUID,
    brand_id: UUID,
    trigger: Trigger,
    wanted: Iterable[Place],
) -> AutonomyDemotion | None:
    """Lower each place by one level for this incident, once. Returns the demotion, or None
    when the incident was handled before. An incident whose places are all at L1 is still
    recorded (with no changes), so it is never looked at again."""
    if trigger.kind not in DEMOTION_TRIGGERS:
        raise ValueError(f"unknown demotion trigger {trigger.kind!r}")
    # The same lock as a person's change, so the two never interleave.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"autonomy:{org_id}"},
    )
    if await handled(session, trigger.kind, trigger.ref):
        return None
    rows = list(
        await session.scalars(
            select(AutonomySetting)
            .where(AutonomySetting.superseded_at.is_(None))
            .order_by(AutonomySetting.created_at, AutonomySetting.id)
        )
    )
    steps, _ = plan(rows, brand_id, wanted)
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    now = datetime.now(UTC)
    reason = f"Lowered automatically: {trigger.reason}"[:500]
    changes: list[dict[str, Any]] = []
    for step in steps:
        p = step.place
        for existing in rows:
            if existing.superseded_at is None and autonomy.Proposed(
                step.after, brand_id, p.department, p.channel, p.action_type
            ).same_scope(existing):
                existing.superseded_at = now
        setting = AutonomySetting(
            organization_id=org_id,
            brand_id=brand_id,
            department=p.department,
            channel=p.channel,
            action_type=p.action_type,
            level=step.after,
            reason=reason,
            set_by=None,
            set_by_type="system",
        )
        session.add(setting)
        await session.flush()
        rows.append(setting)
        changes.append(
            {
                "department": p.department,
                "channel": p.channel,
                "action_type": p.action_type,
                "before": step.before,
                "after": step.after,
                "setting_id": str(setting.id),
            }
        )
    found = AutonomyDemotion(
        organization_id=org_id,
        brand_id=brand_id,
        trigger_kind=trigger.kind,
        trigger_ref=trigger.ref,
        evidence=list(dict.fromkeys((trigger.ref, *trigger.evidence))),
        reason=trigger.reason[:500],
        changes=changes,
    )
    session.add(found)
    await session.flush()
    data = {
        "trigger_kind": trigger.kind,
        "trigger_ref": trigger.ref,
        "evidence": found.evidence,
        "changes": changes,
    }
    await audit.record(session, ctx, DEMOTED, "autonomy_demotion", found.id, data)
    if changes:
        await outbox.emit(
            session, ctx, DEMOTED, "autonomy_demotion", found.id, data, brand_id=brand_id
        )
    return found


async def recent(
    session: AsyncSession, brand_ids: frozenset[UUID] | None, limit: int = 100
) -> list[AutonomyDemotion]:
    """The newest demotions first, limited to the given brands (None: every brand)."""
    query = select(AutonomyDemotion)
    if brand_ids is not None:
        query = query.where(AutonomyDemotion.brand_id.in_(brand_ids))
    rows = await session.scalars(
        query.order_by(AutonomyDemotion.created_at.desc(), AutonomyDemotion.id.desc()).limit(limit)
    )
    return list(rows)
