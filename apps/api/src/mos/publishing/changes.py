"""Editing and deleting published posts (backlog 5.3.3).

A person asks for a change to a post that was published by API: take it down, or update its
text to a newer approved version of the same adaptation (the version must keep the same
media: an edit changes only the text). It goes out only as ``content.delete`` or
``content.edit_published`` through the Action Gateway, asked as that person with their
permissions as they are when it is sent, so a pause or a policy rule stops it and a rule
that needs an approval holds it. The change workflow has the connector worker send it with
a single-use execution token; it is done only once the platform's own read confirms it (the
post no longer returned after a delete, still returned after an edit). Every attempt is its
own gateway request (``change:<id>:<n>``). Sending a delete or an edit twice leaves the post
the same, so an unknown outcome is simply tried again, at most five times.

When it is done, a deleted post's publication becomes ``deleted`` (so the adaptation can go
out there again), and an edited post's publication takes the new version's copy and points
to that version, so what the Studio shows as live is what is live.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.ratelimit import RateLimiter
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.creative import qa as creative_qa
from mos.creative.models import ChannelAdaptation
from mos.governance import approvals, execution
from mos.governance import service as gateway
from mos.governance.models import ActionExecution, ActionRequest, Approval
from mos.iam import service as iam
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.outbox import service as outbox
from mos.publishing.capabilities import NAMES
from mos.publishing.models import (
    CHANGE_FINAL,
    LIVE,
    MAX_CHANGE_ATTEMPTS,
    Publication,
    PublicationChange,
)

DEPARTMENT = "organic_social"
ACTIONS = {"edit": "content.edit_published", "delete": "content.delete"}
# Waits when the platform or our limiter says so, and between unknown outcomes.
RATE_LIMIT_FLOOR = 30.0
# What people read; the platform's own words go to the audit log with the event.
REFUSED = "The platform refused it. Check the post on the platform, then ask again."
NO_ANSWER = "The platform did not answer in time. We check the post before sending it again."
STOPPED = (
    "We were stopped while sending it, so we don't know if the platform made the change. "
    "Check the post on the platform, then ask again if needed."
)


@dataclass(frozen=True)
class ChangeIn:
    kind: str
    idempotency_key: str


@dataclass(frozen=True)
class Requested:
    change: PublicationChange
    created: bool


@dataclass(frozen=True)
class ChangeAttempt:
    status: str
    # Set when the workflow should try again after this long.
    retry_after_seconds: float | None = None
    final: bool = False


@dataclass(frozen=True)
class Changeable:
    """What can be done to a publication's post now, and why not (for the Studio)."""

    delete: bool
    delete_reason: str
    edit: bool
    edit_reason: str
    # The newer approved version an edit would send.
    edit_version: ChannelAdaptation | None


def attempt_key(row: PublicationChange, attempt: int) -> str:
    """The idempotency key of one attempt's gateway request."""
    return f"change:{row.id}:{attempt}"


def _name(channel: str) -> str:
    return NAMES.get(channel, channel)


async def _event(
    session: AsyncSession, ctx: OrgContext, row: PublicationChange, event: str, **data: object
) -> None:
    body = {
        "publication_id": str(row.publication_id),
        "kind": row.kind,
        "status": row.status,
        "reason": row.reason,
        "attempts": row.attempts,
        **data,
    }
    await audit.record(session, ctx, event, "publication_change", row.id, body)
    await outbox.emit(
        session, ctx, event, "publication_change", row.id, body, brand_id=row.brand_id
    )


async def _newer_version(session: AsyncSession, row: Publication) -> ChannelAdaptation | None:
    """The approved version of the post's adaptation that is newer than the one live."""
    current = await session.get(ChannelAdaptation, row.adaptation_id)
    assert current is not None  # noqa: S101 (composite FK)
    return await session.scalar(
        select(ChannelAdaptation).where(
            ChannelAdaptation.brief_id == current.brief_id,
            ChannelAdaptation.channel == current.channel,
            ChannelAdaptation.format == current.format,
            ChannelAdaptation.status == "approved",
            ChannelAdaptation.version > current.version,
        )
    )


def _media_ids(row: Publication) -> list[str]:
    return [str(m.get("asset_version_id")) for m in row.content.get("media", [])]


async def changeable(session: AsyncSession, row: Publication) -> Changeable:
    """Whether the post can be deleted or edited by API now, with the reason when not."""
    if row.mode != "api" or row.status != "published":
        why = (
            "A person posted it: change it on the platform."
            if row.mode == "assisted"
            else "Only a published post can be changed."
        )
        return Changeable(False, why, False, why, None)
    account = await session.get(IntegrationAccount, row.integration_account_id)
    assert account is not None  # noqa: S101 (composite FK)
    publishing = integrations.connector_for(account.platform).profile.publishing
    actions = integrations.connector_for(account.platform).profile.actions
    name = _name(row.channel)
    if account.status != "connected":
        why = f"The {account.display_name} account is {account.status}: reconnect it first."
        return Changeable(False, why, False, why, None)
    deletes = publishing is not None and publishing.deletes and ACTIONS["delete"] in actions
    delete_reason = "" if deletes else f"{name} posts cannot be deleted by API."
    edits = publishing is not None and publishing.edits and ACTIONS["edit"] in actions
    if not edits:
        return Changeable(
            deletes, delete_reason, False, f"{name} posts cannot be edited by API.", None
        )
    newer = await _newer_version(session, row)
    if newer is None:
        return Changeable(
            deletes,
            delete_reason,
            False,
            "Approve a new version of the adaptation first; an edit sends its text.",
            None,
        )
    if [str(v) for v in newer.asset_version_ids] != _media_ids(row):
        return Changeable(
            deletes,
            delete_reason,
            False,
            f"Version {newer.version} changes the media; an edit changes only the text. "
            "Schedule it as a new post instead.",
            newer,
        )
    taken = await session.scalar(
        select(Publication.id).where(
            Publication.adaptation_id == newer.id,
            Publication.integration_account_id == row.integration_account_id,
            Publication.status.in_(LIVE),
        )
    )
    if taken is not None:
        return Changeable(
            deletes,
            delete_reason,
            False,
            f"Version {newer.version} is already going out on this account as its own post.",
            newer,
        )
    return Changeable(deletes, delete_reason, True, "", newer)


async def request(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    publication_id: UUID,
    body: ChangeIn,
) -> Requested:
    """Queue a person's change to a published post; the change workflow sends it. The same
    key for the same change returns it again."""
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person asks to change a published post")
    if body.kind not in ACTIONS:
        raise ProblemError(422, "validation_failed", "a change is an edit or a delete")
    existing = await session.scalar(
        select(PublicationChange).where(PublicationChange.idempotency_key == body.idempotency_key)
    )
    if existing is not None:
        if (existing.brand_id, existing.publication_id, existing.kind) != (
            brand_id,
            publication_id,
            body.kind,
        ):
            raise ProblemError(
                409, "idempotency_conflict", "this key was used for a different change"
            )
        return Requested(existing, created=False)
    row = await session.get(Publication, publication_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("publication")
    can = await changeable(session, row)
    if body.kind == "delete" and not can.delete:
        raise ProblemError(409, "not_deletable", can.delete_reason)
    if body.kind == "edit" and not can.edit:
        raise ProblemError(409, "not_editable", can.edit_reason)
    newer = can.edit_version if body.kind == "edit" else None
    if newer is not None and not await creative_qa.passed(session, "channel_adaptation", newer.id):
        raise ProblemError(
            409, "qa_not_passed", f"version {newer.version}'s newest QA has not passed"
        )
    assert row.integration_account_id is not None  # noqa: S101 (api mode)
    change = PublicationChange(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        publication_id=row.id,
        integration_account_id=row.integration_account_id,
        channel=row.channel,
        kind=body.kind,
        adaptation_id=newer.id if newer is not None else None,
        copy=dict(newer.copy) if newer is not None else None,
        status="queued",
        idempotency_key=body.idempotency_key,
        attempts=0,
        data_realm=row.data_realm,
        requested_by=ctx.user_id,
    )
    session.add(change)
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError:
        raise ProblemError(
            409, "change_in_progress", "this post already has a change on its way"
        ) from None
    await _event(
        session,
        ctx,
        change,
        "publishing.change.requested",
        adaptation_id=str(newer.id) if newer is not None else None,
        version=newer.version if newer is not None else None,
    )
    return Requested(change, created=True)


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    publication_id: UUID | None = None,
    limit: int = 200,
) -> list[PublicationChange]:
    query = select(PublicationChange).where(PublicationChange.brand_id == brand_id)
    if publication_id is not None:
        query = query.where(PublicationChange.publication_id == publication_id)
    query = query.order_by(PublicationChange.created_at.desc(), PublicationChange.id.desc())
    return list(await session.scalars(query.limit(limit)))


# --- sending (the change workflow) -----------------------------------------------------------


def _final(row: PublicationChange) -> ChangeAttempt:
    return ChangeAttempt(row.status, final=True)


async def _set(
    session: AsyncSession,
    ctx: OrgContext,
    row: PublicationChange,
    status: str,
    reason: str | None,
    **data: object,
) -> None:
    row.status = status
    row.reason = reason[:1000] if reason else None
    await session.flush()
    await _event(session, ctx, row, f"publishing.change.{status}", **data)


async def _approval(session: AsyncSession, asked: ActionRequest) -> tuple[str, Approval | None]:
    """ready (with the approval, if one was needed), waiting, or the approval's status."""
    if asked.decision == "allow":
        return "ready", None
    found = await approvals.for_request(session, asked.id)
    status = approvals.effective_status(found) if found is not None else "missing"
    if status == "approved":
        return "ready", found
    if status == "pending":
        return "waiting", None
    return status, None


def _payload(row: PublicationChange, post: Publication) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "change_id": str(row.id),
        "format": post.format,
        "platform_ref": post.external_id,
    }
    if row.copy is not None:
        payload["copy"] = row.copy
    return payload


async def _gateway_request(
    session: AsyncSession,
    row: PublicationChange,
    post: Publication,
    account: IntegrationAccount,
) -> ActionRequest | ProblemError:
    """The newest request while it has not been executed, otherwise a new one asked as the
    person who asked for the change, with their permissions as they are now."""
    if row.action_request_id is not None:
        current = await session.get(ActionRequest, row.action_request_id)
        used = await session.scalar(
            select(ActionExecution.id).where(
                ActionExecution.action_request_id == row.action_request_id
            )
        )
        if current is not None and used is None:
            return current
    try:
        person = await iam.context_for(session, row.organization_id, row.requested_by)
    except ProblemError:
        return ProblemError(
            409, "requester_gone", "the person who asked for it is no longer a member"
        )
    submitted = await gateway.submit(
        session,
        person,
        gateway.ActionRequestIn(
            brand_id=row.brand_id,
            action_type=ACTIONS[row.kind],
            department=DEPARTMENT,
            idempotency_key=attempt_key(row, row.attempts + 1),
            payload=_payload(row, post),
            channel=row.channel,
            target_ref={
                "publication_id": str(post.id),
                "integration_account_id": str(account.id),
                "platform": account.platform,
            },
        ),
        gateway.user_requester(person),
        integrations=integrations.AccountIntegrations(),
    )
    row.action_request_id = submitted.request.id
    return submitted.request


async def _apply(
    session: AsyncSession, ctx: OrgContext, row: PublicationChange, post: Publication
) -> None:
    """The platform shows the change: the publication says so."""
    before = {"status": post.status, "adaptation_id": str(post.adaptation_id)}
    if row.kind == "delete":
        post.status = "deleted"
        post.reason = None
        event = "publishing.publication.deleted"
    else:
        assert row.adaptation_id is not None  # noqa: S101 (edit_has_version)
        assert row.copy is not None  # noqa: S101 (edit_has_version)
        post.content = {**post.content, "copy": dict(row.copy)}
        post.adaptation_id = row.adaptation_id
        event = "publishing.publication.edited"
    await session.flush()
    data = {"before": before, "change_id": str(row.id), "adaptation_id": str(post.adaptation_id)}
    await audit.record(session, ctx, event, "publication", post.id, data)
    await outbox.emit(session, ctx, event, "publication", post.id, data, brand_id=post.brand_id)


async def attempt(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    change_id: UUID,
    limiter: RateLimiter | None = None,
    credentials: CredentialAccess | None = None,
    *,
    steps: bool = False,
) -> ChangeAttempt:
    """One attempt to make the change. With ``steps`` (a ``stepped_session``, as the worker
    runs it) the send is committed as begun before the platform is called, so a worker that
    dies mid-send is never taken for one that never tried (t5-02). ``credentials`` (the
    connector worker's) open the account's sign-in for a platform reached with one (Meta, a
    pasted token)."""
    row = await session.get(PublicationChange, change_id, with_for_update=True)
    if row is None:
        return ChangeAttempt("missing", final=True)
    if row.status in CHANGE_FINAL:
        return _final(row)
    post = await session.get(Publication, row.publication_id, with_for_update=True)
    account = await session.get(IntegrationAccount, row.integration_account_id)
    assert post is not None  # noqa: S101 (composite FK)
    assert account is not None  # noqa: S101 (composite FK)

    if post.status != "published":
        await _set(session, ctx, row, "failed", f"The post is {post.status} now.")
        return _final(row)
    if row.status == "awaiting_approval" and row.action_request_id is not None:
        asked = await session.get(ActionRequest, row.action_request_id)
        assert asked is not None  # noqa: S101 (FK)
        state, _ = await _approval(session, asked)
        if state == "waiting":
            return ChangeAttempt(row.status)
        if state != "ready":
            await _set(session, ctx, row, "failed", f"The approval was {state}.")
            return _final(row)
    if account.status != "connected":
        await _set(
            session,
            ctx,
            row,
            "failed",
            f"The {account.display_name} account is {account.status}: reconnect it, then "
            "ask again.",
        )
        return _final(row)
    if row.kind == "edit" and row.attempts == 0 and row.status == "queued":
        assert row.adaptation_id is not None  # noqa: S101 (check)
        review = await creative_qa.review(
            session, ctx, row.brand_id, "channel_adaptation", row.adaptation_id, pre_publish=True
        )
        if review.outcome == "failed":
            await _set(session, ctx, row, "failed", "The new version's pre-publish QA failed.")
            return _final(row)
        taken = await session.scalar(
            select(Publication.id).where(
                Publication.adaptation_id == row.adaptation_id,
                Publication.integration_account_id == row.integration_account_id,
                Publication.status.in_(LIVE),
            )
        )
        if taken is not None:
            await _set(
                session,
                ctx,
                row,
                "failed",
                "The new version was scheduled on this account as its own post meanwhile.",
            )
            return _final(row)

    asked_now = await _gateway_request(session, row, post, account)
    if isinstance(asked_now, ProblemError):
        await _set(session, ctx, row, "failed", asked_now.title)
        return _final(row)
    if asked_now.decision == "deny":
        reasons = "; ".join(str(r.get("message")) for r in asked_now.reasons)
        await _set(session, ctx, row, "failed", f"Your controls stopped it: {reasons}")
        return _final(row)
    state, approval = await _approval(session, asked_now)
    if state == "waiting":
        if row.status != "awaiting_approval":
            await _set(session, ctx, row, "awaiting_approval", None)
        return ChangeAttempt(row.status)
    if state != "ready":
        await _set(session, ctx, row, "failed", f"The approval was {state}.")
        return _final(row)

    token = execution.issue(tokens.key, ctx, asked_now, tokens.ttl_seconds, approval)
    try:
        done = await worker.execute(
            session,
            ctx,
            store,
            tokens,
            token,
            limiter,
            account_id=account.id,
            credentials=credentials,
            steps=steps,
        )
    except ProblemError as problem:
        if problem.status == 429:
            detail = problem.detail if isinstance(problem.detail, dict) else {}
            wait = float(detail.get("retry_after_seconds", RATE_LIMIT_FLOOR))
            return ChangeAttempt(row.status, retry_after_seconds=max(wait, 1.0))
        await _set(session, ctx, row, "failed", problem.title)
        return _final(row)

    executed = done.execution
    row.attempts += 1
    if executed.error == worker.STOPPED:
        # A change is never read back before it is sent again: a person checks the post.
        await _set(session, ctx, row, "failed", STOPPED, error=executed.error)
        return _final(row)
    if executed.status == "succeeded" and executed.verified:
        row.verified_at = datetime.now(UTC)
        await _set(session, ctx, row, "done", None)
        await _apply(session, ctx, row, post)
        return _final(row)
    if executed.status == "failed":
        error = executed.error or "the platform refused it"
        if error == "credential expired":
            await _set(
                session,
                ctx,
                row,
                "failed",
                f"The {account.display_name} sign-in expired: reconnect it, then ask again.",
            )
            return _final(row)
        if error.startswith("rate limited"):
            await session.flush()
            return ChangeAttempt(row.status, retry_after_seconds=RATE_LIMIT_FLOOR)
        # The platform's own words go to the audit log; people read a plain sentence.
        await _set(session, ctx, row, "failed", REFUSED, error=error)
        return _final(row)
    reason = (
        "Sent, but the platform's read does not show the change yet."
        if executed.status == "succeeded"
        else NO_ANSWER
    )
    if row.attempts >= MAX_CHANGE_ATTEMPTS:
        await _set(
            session,
            ctx,
            row,
            "failed",
            f"{reason} Stopped after {MAX_CHANGE_ATTEMPTS} attempts: check the post on the "
            "platform, then ask again if needed.",
            error=executed.error,
        )
        return _final(row)
    await _set(session, ctx, row, "unknown", reason, error=executed.error)
    return ChangeAttempt(row.status, retry_after_seconds=RATE_LIMIT_FLOOR)


async def gave_up(session: AsyncSession, ctx: OrgContext, change_id: UUID) -> ChangeAttempt:
    """Its workflow stopped trying after a long outage (t5-01): the change ends failed,
    saying whether the platform may have made it, so it is never left "in progress"."""
    row = await session.get(PublicationChange, change_id, with_for_update=True)
    if row is None:
        return ChangeAttempt("missing", final=True)
    if row.status in CHANGE_FINAL:
        return _final(row)
    gone = await worker.may_have_gone(session, row.action_request_id)
    await _set(session, ctx, row, "failed", worker.GAVE_UP_UNKNOWN if gone else worker.GAVE_UP)
    return _final(row)


async def check(session: AsyncSession, change_id: UUID) -> ChangeAttempt:
    """Where a change stands, for the workflow's waits."""
    row = await session.get(PublicationChange, change_id)
    if row is None:
        return ChangeAttempt("missing", final=True)
    return ChangeAttempt(row.status, final=row.status in CHANGE_FINAL)
