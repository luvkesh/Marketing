"""Scheduling publications (backlog 5.3.1).

Only an approved adaptation whose newest QA passed can be scheduled. Scheduling to an
account that publishes the format by API asks the Action Gateway (``content.publish``) right
away, as the person scheduling it: a refusal schedules nothing and is returned with its
reasons, an approval requirement keeps the publication waiting for it, and an ``allow``
schedules it. The publish workflow (5.3.2) runs it at its time; the pause switches and the
pre-publish QA are checked again then. Everything else is assisted mode: a person posts it.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.creative import adaptations
from mos.creative import qa as creative_qa
from mos.creative.models import AssetVersion
from mos.governance import service as gateway
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.outbox import service as outbox
from mos.planning.models import CalendarEntry
from mos.publishing import capabilities
from mos.publishing.models import LIVE, OPEN, Publication

DEPARTMENT = "organic_social"
EARLIEST = timedelta(minutes=-1)
LATEST = timedelta(days=400)
# Rescheduling a held publication releases the hold (after reconnecting, say); QA and the
# gateway are checked again at its new time.
RESCHEDULABLE = ("awaiting_approval", "scheduled", "awaiting_person", "held")
CANCELLABLE = ("awaiting_approval", "scheduled", "held", "awaiting_person")


@dataclass(frozen=True)
class ScheduleIn:
    adaptation_id: UUID
    account_id: UUID | None
    scheduled_at: datetime | None
    idempotency_key: str


@dataclass(frozen=True)
class Scheduled:
    publication: Publication | None
    created: bool = False
    # A gateway refusal, raised by the route after the decision is committed.
    problem: ProblemError | None = None


def attempt_key(publication: Publication, attempt: int) -> str:
    """The idempotency key of one attempt's gateway request."""
    return f"publication:{publication.id}:{attempt}"


async def get(session: AsyncSession, brand_id: UUID, publication_id: UUID) -> Publication:
    row = await session.get(Publication, publication_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("publication")
    return row


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    adaptation_id: UUID | None = None,
    status: str | None = None,
    limit: int = 200,
) -> list[Publication]:
    query = select(Publication).where(Publication.brand_id == brand_id)
    if adaptation_id is not None:
        query = query.where(Publication.adaptation_id == adaptation_id)
    if status is not None:
        query = query.where(Publication.status == status)
    query = query.order_by(Publication.scheduled_at.desc(), Publication.id.desc()).limit(limit)
    return list(await session.scalars(query))


def _when(value: datetime, now: datetime) -> datetime:
    if value.tzinfo is None:
        raise ProblemError(422, "validation_failed", "give the time with its UTC offset")
    value = value.astimezone(UTC)
    if value < now + EARLIEST:
        raise ProblemError(422, "scheduled_in_past", "choose a time that has not passed")
    if value > now + LATEST:
        raise ProblemError(422, "scheduled_too_far", "schedule at most 400 days ahead")
    return value


async def _media(session: AsyncSession, version_ids: list[UUID]) -> list[dict[str, Any]]:
    rows = {
        v.id: v
        for v in await session.scalars(select(AssetVersion).where(AssetVersion.id.in_(version_ids)))
    }
    out = []
    for vid in version_ids:
        v = rows[vid]
        out.append(
            {
                "asset_version_id": str(v.id),
                "sha256": v.sha256,
                "mime": v.detected_type or v.declared_type,
            }
        )
    return out


async def _account(
    session: AsyncSession, brand_id: UUID, account_id: UUID, channel: str
) -> IntegrationAccount:
    row = await integrations.get_account(session, brand_id, account_id)
    if row.status == "revoked":
        raise ProblemError(409, "account_revoked", "this account is no longer connected")
    if row.channel != channel:
        raise ProblemError(
            422,
            "channel_mismatch",
            f"the adaptation is for {channel}, the account for {row.channel}",
        )
    return row


async def schedule(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, req: ScheduleIn
) -> Scheduled:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person schedules publications")
    existing = await session.scalar(
        select(Publication).where(Publication.idempotency_key == req.idempotency_key)
    )
    if existing is not None:
        if (existing.brand_id, existing.adaptation_id, existing.integration_account_id) != (
            brand_id,
            req.adaptation_id,
            req.account_id,
        ):
            raise ProblemError(
                409, "idempotency_conflict", "this idempotency key was used for another publication"
            )
        return Scheduled(existing)

    adaptation = await adaptations.get(session, brand_id, req.adaptation_id)
    if adaptation.status != "approved":
        raise ProblemError(409, "adaptation_not_approved", "only an approved adaptation goes out")
    if not await creative_qa.passed(session, "channel_adaptation", adaptation.id):
        raise ProblemError(409, "qa_not_passed", "the adaptation's newest QA has not passed")

    account = None
    if req.account_id is not None:
        account = await _account(session, brand_id, req.account_id, adaptation.channel)
        if adaptation.data_realm == "demo" and account.data_realm != "demo":
            raise ProblemError(
                422, "realm_mismatch", "content made on demo data goes only to demo accounts"
            )
        mode, reason = await capabilities.account_mode(session, account, adaptation.format)
    else:
        mode, reason = "assisted", "No account was chosen; a person posts it."

    live = await session.scalar(
        select(Publication.id).where(
            Publication.adaptation_id == adaptation.id,
            Publication.integration_account_id.is_(None)
            if account is None
            else Publication.integration_account_id == account.id,
            Publication.status.in_(LIVE),
        )
    )
    if live is not None:
        raise ProblemError(
            409, "already_scheduled", "this adaptation is already going out there", [str(live)]
        )

    entry = await session.get(CalendarEntry, adaptation.calendar_entry_id)
    assert entry is not None  # noqa: S101 (composite FK)
    now = datetime.now(UTC)
    if req.scheduled_at is not None:
        when = _when(req.scheduled_at, now)
    elif entry.planned_at >= now + EARLIEST:
        when = _when(entry.planned_at, now)
    else:
        raise ProblemError(
            422, "scheduled_in_past", "the calendar time has passed; choose a new time"
        )

    publication_id = uuid7()
    content = {
        "publication_id": str(publication_id),
        "format": adaptation.format,
        "copy": dict(adaptation.copy),
        "media": await _media(session, list(adaptation.asset_version_ids)),
    }
    row = Publication(
        id=publication_id,
        organization_id=ctx.org_id,
        brand_id=brand_id,
        adaptation_id=adaptation.id,
        integration_account_id=account.id if account is not None else None,
        channel=adaptation.channel,
        format=adaptation.format,
        mode=mode,
        mode_reason=reason or None,
        status="awaiting_person" if mode == "assisted" else "scheduled",
        scheduled_at=when,
        timezone=entry.timezone,
        idempotency_key=req.idempotency_key,
        content=content,
        attempts=0,
        data_realm=account.data_realm if account is not None else adaptation.data_realm,
        scheduled_by=ctx.user_id,
    )
    if mode == "api":
        assert account is not None  # noqa: S101 (api mode needs an account)
        submitted = await gateway.submit(
            session,
            ctx,
            gateway.ActionRequestIn(
                brand_id=brand_id,
                action_type="content.publish",
                department=DEPARTMENT,
                idempotency_key=attempt_key(row, 1),
                payload=content,
                channel=adaptation.channel,
                target_ref={
                    "publication_id": str(publication_id),
                    "integration_account_id": str(account.id),
                    "platform": account.platform,
                },
            ),
            gateway.user_requester(ctx),
            integrations=integrations.AccountIntegrations(),
        )
        request = submitted.request
        if request.decision == "deny":
            return Scheduled(
                None,
                problem=ProblemError(
                    403,
                    "action_not_allowed",
                    "the Action Gateway refused it",
                    {"action_request_id": str(request.id), "reasons": request.reasons},
                ),
            )
        row.action_request_id = request.id
        if request.decision == "needs_approval":
            row.status = "awaiting_approval"
    session.add(row)
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError:
        raise ProblemError(
            409, "already_scheduled", "this adaptation is already going out there"
        ) from None
    data = {
        "adaptation_id": str(adaptation.id),
        "integration_account_id": str(account.id) if account is not None else None,
        "mode": mode,
        "status": row.status,
        "scheduled_at": when.isoformat(),
        "action_request_id": str(row.action_request_id) if row.action_request_id else None,
    }
    await audit.record(
        session, ctx, "publishing.publication.scheduled", "publication", row.id, data
    )
    await outbox.emit(
        session,
        ctx,
        "publishing.publication.scheduled",
        "publication",
        row.id,
        data,
        brand_id=brand_id,
    )
    return Scheduled(row, created=True)


async def reschedule(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, publication_id: UUID, when: datetime
) -> Publication:
    row = await get(session, brand_id, publication_id)
    await session.refresh(row, with_for_update=True)
    if row.status not in RESCHEDULABLE:
        raise ProblemError(409, "not_reschedulable", f"a {row.status} publication keeps its time")
    before, held = row.scheduled_at, row.status == "held"
    row.scheduled_at = _when(when, datetime.now(UTC))
    if held:
        row.status, row.reason = "scheduled", None
    await session.flush()
    await session.refresh(row)
    data = {
        "from": before.isoformat(),
        "to": row.scheduled_at.isoformat(),
        "released": held,
        "mode": row.mode,
    }
    await audit.record(
        session, ctx, "publishing.publication.rescheduled", "publication", row.id, data
    )
    await outbox.emit(
        session,
        ctx,
        "publishing.publication.rescheduled",
        "publication",
        row.id,
        data,
        brand_id=brand_id,
    )
    return row


async def cancel(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, publication_id: UUID
) -> Publication:
    row = await get(session, brand_id, publication_id)
    await session.refresh(row, with_for_update=True)
    if row.status == "cancelled":
        return row
    if row.status not in CANCELLABLE:
        raise ProblemError(
            409, "not_cancellable", f"a {row.status} publication cannot be cancelled"
        )
    previous = row.status
    row.status = "cancelled"
    row.cancelled_by = ctx.user_id
    row.cancelled_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(row)
    data = {"from": previous}
    await audit.record(
        session, ctx, "publishing.publication.cancelled", "publication", row.id, data
    )
    await outbox.emit(
        session,
        ctx,
        "publishing.publication.cancelled",
        "publication",
        row.id,
        data,
        brand_id=brand_id,
    )
    return row


__all__ = [
    "OPEN",
    "Publication",
    "ScheduleIn",
    "Scheduled",
    "cancel",
    "get",
    "listed",
    "reschedule",
    "schedule",
]
