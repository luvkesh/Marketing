"""Adaptation production (backlog 4.2.2): approved master content becomes adaptations for
the channel formats a person chose, each passed by its QA checks and the Brand Guardian's
review, ready for a person to approve.

A person asks (``request``) with the formats and the stored assets each shows; formats the
assets cannot fill (too few or too many media, wrong kinds or sizes) and assets without a
licence for the day it goes out are refused at once, since the social writer cannot fix
them. The ``AdaptationProduction`` workflow starts from the outbox event and works in
cycles. In each, the social writer adapts the formats still to write in one run
(``record_adaptations`` keeps each adaptation from the agent's stored run, in the run's
name, and sends it to QA); an adaptation the format refuses or whose checks fail stays to
write, with the problems found, and one that passed them goes to the Brand Guardian
(``record_review``). The next cycle gives the social writer only what is still to write,
with the earlier text and its problems (``revisions``). After the third cycle anything
still failing escalates to a person; adaptations that failed their last review stay in QA
for that person. Adaptations that pass wait in QA for a person to approve them; the
workflow never approves content.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import Adaptations, AdaptRevision, AdaptText
from mos.agents.models import AgentExecution
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import adaptations, ahead, checks, claims, formats, licences, qa, qa_team
from mos.creative.models import (
    MAX_PRODUCTION_CYCLES,
    MAX_PRODUCTION_TARGETS,
    OPEN_PRODUCTION,
    AdaptationProduction,
    ChannelAdaptation,
    MasterContent,
    QaReview,
)
from mos.creative.production import MAX_PROBLEMS, problems_of
from mos.outbox import service as outbox
from mos.planning.calendar import local_of
from mos.planning.models import CalendarEntry
from mos.plans import credits

WRITER: Final = "d4.social_writer"
ADAPT_CONTRACT: Final = "creative.adaptations@1"
REQUESTED: Final = "creative.adaptation_production_requested"
MISSING: Final = "No adaptation was written for this format."
# The writer cannot fix these: the production fails rather than spend its cycles.
_FATAL: Final = frozenset({"master_not_approved", "entry_cancelled", "author_required"})
_WRITE: Final = frozenset({"creative.write"})
_UNLICENSED: Final = frozenset({"missing", "expired", "not_started"})
Target = dict[str, Any]


@dataclass(frozen=True)
class TargetIn:
    """A format to adapt to and the stored asset versions it shows, in order."""

    channel: str
    format: str
    asset_version_ids: tuple[UUID, ...] = ()


async def unfit(
    session: AsyncSession, brand_id: UUID, target: "TargetIn", on: date
) -> list[dict[str, str]]:
    """What in the target a writer could not fix (media against the format, licences on
    the day), for a caller that wants to know before content is written."""
    return await _check_target(session, brand_id, target, on)


def key_of(target: Mapping[str, Any]) -> str:
    return f"{target['channel']}/{target['format']}"


def _credit_key(production_id: UUID) -> str:
    return f"adaptations:{production_id}"


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.actor_id is None:
        raise ProblemError(403, "person_required", "a person asks for adaptations")
    return ctx.actor_id


async def get(session: AsyncSession, brand_id: UUID, production_id: UUID) -> AdaptationProduction:
    row = await session.get(AdaptationProduction, production_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("adaptation production")
    return row


async def _locked(session: AsyncSession, production_id: UUID) -> AdaptationProduction:
    row = await session.get(AdaptationProduction, production_id, with_for_update=True)
    if row is None:
        raise not_found("adaptation production")
    return row


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    master_content_id: UUID | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[AdaptationProduction]:
    """Newest first."""
    query = select(AdaptationProduction).where(AdaptationProduction.brand_id == brand_id)
    if master_content_id is not None:
        query = query.where(AdaptationProduction.master_content_id == master_content_id)
    if status is not None:
        query = query.where(AdaptationProduction.status == status)
    rows = await session.scalars(
        query.order_by(
            AdaptationProduction.created_at.desc(), AdaptationProduction.id.desc()
        ).limit(limit)
    )
    return list(rows)


async def _check_target(
    session: AsyncSession, brand_id: UUID, target: TargetIn, on: date
) -> list[dict[str, str]]:
    """What in the target the social writer could not fix: its media against the format's
    limits, and licences on the day it goes out. Unknown formats and unusable assets
    refuse at once."""
    limits = formats.limits(target.channel, target.format)
    if limits is None:
        raise ProblemError(
            422,
            "unknown_format",
            f"{target.channel} {target.format} is not a calendar format",
            [f"{f.channel}/{f.format}" for f in formats.ordered()],
        )
    shown = await adaptations.asset_media(session, brand_id, target.asset_version_ids)
    where = f"{target.channel}/{target.format}"
    found = [
        {"target": where, "field": b.field, "rule": b.rule}
        for b in formats.breaches(limits, {}, shown)
    ]
    for s in await licences.shown(session, brand_id, list(target.asset_version_ids), on):
        if s.state in _UNLICENSED:
            rule = {
                "missing": checks.NO_RIGHT,
                "expired": f"The right to use it ends before the day it goes out ({s.expires_on})",
                "not_started": f"The right to use it starts after the day it goes out "
                f"({s.starts_on})",
            }[s.state]
            found.append(
                {"target": where, "field": f"asset_version_ids[{s.position}]", "rule": rule}
            )
    return found


async def request(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    master_content_id: UUID,
    targets: Sequence[TargetIn],
) -> AdaptationProduction:
    """A person asks for adaptations of approved master content to the formats given.
    Refused while the master content has a production at work, or a format has a version
    someone is writing or checking."""
    who = _person(ctx)
    master = await session.get(MasterContent, master_content_id, with_for_update=True)
    if master is None or master.brand_id != brand_id:
        raise not_found("master content")
    if not await ahead.master_written_from(session, master):
        raise ProblemError(
            409, "master_not_approved", "adaptations are made from approved master content"
        )
    entry = await session.get(CalendarEntry, master.calendar_entry_id)
    if entry is None or entry.status == "cancelled":
        raise ProblemError(409, "entry_cancelled", "the calendar entry was cancelled")
    if not 1 <= len(targets) <= MAX_PRODUCTION_TARGETS:
        raise ProblemError(
            422, "targets_required", f"ask for 1 to {MAX_PRODUCTION_TARGETS} formats"
        )
    keys = [f"{t.channel}/{t.format}" for t in targets]
    if len(set(keys)) != len(keys):
        raise ProblemError(422, "duplicate_target", "ask for each format once")

    on = max(local_of(entry).date(), await claims.today(session, brand_id))
    unfit: list[dict[str, str]] = []
    for target in targets:
        unfit += await _check_target(session, brand_id, target, on)
    if unfit:
        raise ProblemError(
            422,
            "assets_unfit",
            "the assets do not fit the formats or are not licensed; the writer cannot fix this",
            unfit,
        )

    busy = await session.scalar(
        select(AdaptationProduction.id).where(
            AdaptationProduction.master_content_id == master.id,
            AdaptationProduction.status.in_(OPEN_PRODUCTION),
        )
    )
    if busy is not None:
        raise ProblemError(
            409,
            "production_in_progress",
            "adaptations of this content are being produced",
            {"production_id": str(busy)},
        )
    open_versions = await session.scalars(
        select(ChannelAdaptation).where(
            ChannelAdaptation.brief_id == master.brief_id,
            ChannelAdaptation.status.in_(("draft", "in_qa")),
        )
    )
    taken = [a for a in open_versions if f"{a.channel}/{a.format}" in keys]
    if taken:
        raise ProblemError(
            409,
            "adaptation_in_progress",
            "a version of these formats is being written or checked",
            [
                {"channel_adaptation_id": str(a.id), "channel": a.channel, "format": a.format}
                for a in taken
            ],
        )

    row = AdaptationProduction(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        master_content_id=master.id,
        status="requested",
        requested_by=who,
        cycles=0,
        targets=[
            {
                "channel": t.channel,
                "format": t.format,
                "asset_version_ids": [str(a) for a in t.asset_version_ids],
                "adaptation_id": None,
                "state": "pending",
                "problems": [],
                "attempt": None,
                "execution_id": None,
                "note": None,
            }
            for t in targets
        ],
        data_realm=master.data_realm,
    )
    session.add(row)
    await session.flush()
    # A post's price covers its first channel version; a priced plan pays for each one more
    # when it is asked for, and a production that fails gives them back.
    earlier = await session.scalar(
        select(AdaptationProduction.id)
        .where(
            AdaptationProduction.master_content_id == master.id,
            AdaptationProduction.id != row.id,
            AdaptationProduction.status != "failed",
        )
        .limit(1)
    )
    extra = len(targets) - (1 if earlier is None else 0)
    if extra > 0:
        await credits.spend(
            session, ctx, "channel_version", key=_credit_key(row.id), by="adaptation production",
            units=extra,
        )  # fmt: skip
    data = {"brand_id": str(brand_id), "master_content_id": str(master.id), "targets": keys}
    await audit.record(
        session, ctx, "adaptation_production.requested", "adaptation_production", row.id, data
    )
    await outbox.emit(
        session, ctx, REQUESTED, "adaptation_production", row.id, data, brand_id=brand_id
    )
    return row


async def start(
    session: AsyncSession, ctx: OrgContext, production_id: UUID, instance_id: UUID
) -> AdaptationProduction:
    row = await _locked(session, production_id)
    if row.status != "requested":
        return row
    row.status, row.workflow_instance_id = "writing", instance_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "adaptation_production.started",
        "adaptation_production",
        row.id,
        {"workflow_instance_id": str(instance_id)},
    )
    return row


def to_write(row: AdaptationProduction) -> list[Target]:
    """The targets the social writer adapts in the next cycle."""
    return [t for t in row.targets if t["state"] == "pending"]


def next_review(row: AdaptationProduction) -> Target | None:
    """The first adaptation that passed its checks and waits for the Brand Guardian."""
    return next((t for t in row.targets if t["state"] == "reviewing"), None)


def _texts(copy: Mapping[str, Any]) -> list[AdaptText]:
    out = []
    for name, value in list(copy.items())[:10]:
        if isinstance(value, str):
            out.append(AdaptText(name=name, text=value[:20_000]))
        else:
            out.append(AdaptText(name=name, items=[v[:5_000] for v in value][:50]))
    return out


async def revisions(session: AsyncSession, row: AdaptationProduction) -> list[AdaptRevision]:
    """For each target still to write after a failed attempt: the text it had (the newest
    version, or the attempt the format refused) and the problems found."""
    out = []
    for t in to_write(row):
        if not t["problems"]:
            continue
        copy: Mapping[str, Any] | None = t.get("attempt")
        if copy is None and t["adaptation_id"] is not None:
            version = await session.get(ChannelAdaptation, UUID(t["adaptation_id"]))
            copy = None if version is None else version.copy
        out.append(
            AdaptRevision(
                channel=t["channel"],
                format=t["format"],
                texts=_texts(copy or {}),
                problems=[p[:500] for p in t["problems"][:MAX_PROBLEMS]],
            )
        )
    return out


def _writer(run: AgentExecution) -> OrgContext:
    """The social writer's run, acting on what it wrote (never a decision)."""
    return OrgContext(run.organization_id, "agent", run.id, permissions=_WRITE)


def _refusal(problem: ProblemError) -> list[str]:
    """A refused adaptation's problems, one line each, as the writer reads them."""
    if problem.code == "over_format_limit" and isinstance(problem.detail, list):
        return [f"{d['field']}: {d['rule']}"[:500] for d in problem.detail][:MAX_PROBLEMS]
    line = problem.title
    if isinstance(problem.detail, list) and problem.detail:
        line += f" ({', '.join(str(d) for d in problem.detail[:10])})"
    return [line[:500]]


async def _newest_failed(session: AsyncSession, adaptation_id: UUID) -> QaReview | None:
    newest = await session.scalar(
        select(QaReview)
        .where(QaReview.channel_adaptation_id == adaptation_id)
        .order_by(QaReview.created_at.desc(), QaReview.id.desc())
        .limit(1)
    )
    return newest if newest is not None and newest.outcome == "failed" else None


async def _back_to_writer(
    session: AsyncSession,
    row: AdaptationProduction,
    target: Target,
    problems: list[str],
) -> None:
    """The target is to write again. While cycles are left its version returns to draft,
    with the problems, as its writer; after the last, it stays in QA for a person."""
    target["state"] = "pending"
    target["problems"] = problems or ["The review failed; revise the adaptation."]
    if row.cycles >= MAX_PRODUCTION_CYCLES or target["adaptation_id"] is None:
        return
    version = await session.get(ChannelAdaptation, UUID(target["adaptation_id"]))
    run = (
        None
        if version is None or version.agent_execution_id is None
        else await session.get(AgentExecution, version.agent_execution_id)
    )
    if version is None or run is None or version.status != "in_qa":
        return
    await adaptations.move(
        session,
        _writer(run),
        row.brand_id,
        version.id,
        target="draft",
        note=("Revise: " + "; ".join(target["problems"]))[:2000],
        now=datetime.now(UTC),
    )


async def _close(
    session: AsyncSession,
    ctx: OrgContext,
    row: AdaptationProduction,
    status: str,
    reason: str | None,
) -> AdaptationProduction:
    row.status, row.reason, row.finished_at = status, reason, datetime.now(UTC)
    await session.flush()
    if status == "failed":
        await credits.refund(
            session, ctx, key=_credit_key(row.id), by="adaptation production",
            reason="the channel versions could not be written",
        )  # fmt: skip
    await audit.record(
        session,
        ctx,
        f"adaptation_production.{status}",
        "adaptation_production",
        row.id,
        {
            "cycles": row.cycles,
            "reason": reason,
            "targets": {key_of(t): t["state"] for t in row.targets},
        },
    )
    return row


async def _settle(
    session: AsyncSession, ctx: OrgContext, row: AdaptationProduction, targets: list[Target]
) -> AdaptationProduction:
    """Keeps the targets and says what the production waits for: reviews, the next cycle,
    a person (all passed, or the last cycle failed)."""
    row.targets = targets  # a new list, so the JSONB column is written
    await session.flush()
    if any(t["state"] == "reviewing" for t in targets):
        row.status = "reviewing"
        await session.flush()
        return row
    failing = [t for t in targets if t["state"] == "pending"]
    if not failing:
        unreviewed = [t["note"] for t in targets if t.get("note")]
        return await _close(session, ctx, row, "ready", unreviewed[0] if unreviewed else None)
    if row.cycles >= MAX_PRODUCTION_CYCLES:
        why = f"{len(failing)} of {len(targets)} formats failed after {row.cycles} cycles: " + (
            "; ".join(f"{key_of(t)}: {', '.join(t['problems'][:3])}" for t in failing)
        )
        return await _close(session, ctx, row, "escalated", why[:1000])
    row.status = "writing"
    await session.flush()
    return row


async def _run_output(
    session: AsyncSession, row: AdaptationProduction, execution_id: UUID, contract: str
) -> AgentExecution:
    run = await session.get(AgentExecution, execution_id)
    if run is None or run.brand_id != row.brand_id:
        raise not_found("agent execution")
    if run.status != "succeeded" or run.output_contract != contract or run.output is None:
        raise ProblemError(422, "no_output", "the run gave no usable answer")
    return run


def _copy(texts: Sequence[AdaptText]) -> dict[str, str | list[str]]:
    return {t.name: (list(t.items) if t.items is not None else t.text or "") for t in texts}


async def record_adaptations(
    session: AsyncSession, ctx: OrgContext, production_id: UUID, execution_id: UUID
) -> AdaptationProduction:
    """Keeps the social writer's adaptations from its stored run, in the run's name, one
    per target still to write, and sends each to QA. The same run again finds them."""
    row = await _locked(session, production_id)
    if row.status != "writing":
        return row
    if any(t.get("execution_id") == str(execution_id) for t in row.targets):
        return row
    if row.cycles >= MAX_PRODUCTION_CYCLES:
        raise ProblemError(409, "no_cycles_left", "this production has used its cycles")
    run = await _run_output(session, row, execution_id, ADAPT_CONTRACT)
    master = await session.get(MasterContent, row.master_content_id)
    entry = None if master is None else await session.get(CalendarEntry, master.calendar_entry_id)
    if master is None or not await ahead.master_written_from(session, master):
        return await _close(
            session, ctx, row, "failed", "The master content is no longer approved."
        )
    if entry is None or entry.status == "cancelled":
        return await _close(session, ctx, row, "failed", "The calendar entry was cancelled.")
    answer = Adaptations.model_validate(run.output)
    written = {f"{a.channel}/{a.format}": a for a in answer.adaptations}
    writer = _writer(run)
    row.cycles += 1
    targets = [dict(t) for t in row.targets]
    kept: dict[str, str] = {}
    for target in targets:
        if target["state"] != "pending":
            continue
        target["execution_id"] = str(run.id)
        adapted = written.get(key_of(target))
        if adapted is None:
            target["problems"], target["attempt"] = [MISSING], None
            continue
        copy = _copy(adapted.texts)
        current = (
            None
            if target["adaptation_id"] is None
            else await session.get(ChannelAdaptation, UUID(target["adaptation_id"]))
        )
        try:
            async with session.begin_nested():
                version = await adaptations.create(
                    session,
                    writer,
                    row.brand_id,
                    row.master_content_id,
                    channel=target["channel"],
                    format=target["format"],
                    mode=adapted.mode,
                    copy=copy,
                    asset_version_ids=[UUID(a) for a in target["asset_version_ids"]],
                    based_on_id=(
                        current.id if current is not None and current.status == "draft" else None
                    ),
                )
        except ProblemError as problem:
            if problem.code in _FATAL:
                raise
            await _back_to_writer(session, row, target, _refusal(problem))
            target["attempt"] = copy
            continue
        target["adaptation_id"], target["attempt"] = str(version.id), None
        kept[key_of(target)] = str(version.id)
        await adaptations.move(
            session,
            writer,
            row.brand_id,
            version.id,
            target="in_qa",
            note=None,
            now=datetime.now(UTC),
        )
        if await qa.passed(session, "channel_adaptation", version.id):
            target["state"], target["problems"] = "reviewing", []
        else:
            failed = await _newest_failed(session, version.id)
            await _back_to_writer(
                session, row, target, [] if failed is None else problems_of(failed)
            )
    await audit.record(
        session,
        ctx,
        "adaptation_production.written",
        "adaptation_production",
        row.id,
        {"cycle": row.cycles, "agent_execution_id": str(run.id), "adaptations": kept},
    )
    return await _settle(session, ctx, row, targets)


def _reviewing(row: AdaptationProduction, adaptation_id: UUID) -> int | None:
    for i, t in enumerate(row.targets):
        if t["state"] == "reviewing" and t["adaptation_id"] == str(adaptation_id):
            return i
    return None


async def record_review(
    session: AsyncSession,
    ctx: OrgContext,
    production_id: UUID,
    adaptation_id: UUID,
    execution_id: UUID,
) -> AdaptationProduction:
    """Keeps a QA team reviewer's review of one adaptation (the Brand Guardian's, then the
    content critic's): passed, the next reviewer reads it, or, after the last, it waits in QA
    for a person; failed, it is to write again in the next cycle."""
    row = await _locked(session, production_id)
    index = _reviewing(row, adaptation_id)
    if row.status != "reviewing" or index is None:
        return row
    review = await qa_team.record(
        session, ctx, row.brand_id, "channel_adaptation", adaptation_id, execution_id
    )
    targets = [dict(t) for t in row.targets]
    if review.outcome == "passed":
        if await qa_team.next_reviewer(session, "channel_adaptation", adaptation_id):
            return row  # the next reviewer of the QA team reads it
        targets[index]["state"] = "passed"
    else:
        await _back_to_writer(session, row, targets[index], problems_of(review))
    return await _settle(session, ctx, row, targets)


async def go_without_review(
    session: AsyncSession, ctx: OrgContext, production_id: UUID, adaptation_id: UUID, why: str
) -> AdaptationProduction:
    """No Brand Guardian could review the adaptation: it waits in QA for a person, who
    decides without an AI review."""
    row = await _locked(session, production_id)
    index = _reviewing(row, adaptation_id)
    if row.status != "reviewing" or index is None:
        return row
    targets = [dict(t) for t in row.targets]
    targets[index]["state"], targets[index]["note"] = "passed", why[:500]
    return await _settle(session, ctx, row, targets)


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, production_id: UUID, reason: str
) -> AdaptationProduction:
    row = await _locked(session, production_id)
    if row.status not in OPEN_PRODUCTION:
        return row
    return await _close(session, ctx, row, "failed", reason[:1000])
