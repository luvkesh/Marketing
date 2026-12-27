"""The brand's WhatsApp message templates (backlog 6.6.1).

A template is made from an approved ``whatsapp/broadcast`` adaptation whose newest QA
passed: its header, text, footer and buttons become the template's header, body, footer
and quick-reply buttons, within Meta's limits (the format's, ``mos.creative.formats``). A
person with ``actions.execute`` names it (lower-case letters, digits and ``_``), picks its
language and category (marketing or utility), and asks to submit it: the gateway decides
then (``whatsapp.template_submit``, department ``organic_social``, as that person), and the
WhatsAppTemplate workflow submits it through the connector worker. A submission whose
answer was lost is found by name before anything is sent again (Meta keeps one template per
name and language); that attempt is a new gateway request, asked as the same person. A
header with an image, video or document needs Meta's upload of a sample first, which is not
built: such content is refused (``media_not_built``). Text with ``{{`` variables is refused
too: the product sends no variables.

Meta reviews it; the account's sync (resource ``message_templates``) brings every template
of the account and its status (``mirror``): ours move from pending to approved, rejected,
paused or disabled, and templates made in WhatsApp Manager are kept too, so the brand sees
all of them. A template no longer listed is ``deleted``. Only an ``approved`` template is
ever broadcast (6.6.2).
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import TemplateRead, WhatsApp
from mos.connectors.whatsapp_cloud import parse
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.creative import adaptations
from mos.creative import qa as creative_qa
from mos.creative.models import ChannelAdaptation
from mos.governance import approvals, execution
from mos.governance import service as gateway
from mos.governance.models import ActionExecution, ActionRequest, Approval
from mos.iam import service as iam
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.outbox import service as outbox
from mos.whatsapp.models import (
    CATEGORIES,
    IN_FLIGHT,
    MAX_SUBMIT_ATTEMPTS,
    REVIEWED,
    WhatsAppTemplate,
)

ACTION: Final = "whatsapp.template_submit"
DEPARTMENT: Final = "organic_social"
CHANNEL: Final = "whatsapp"
FORMAT: Final = "broadcast"
QUEUED: Final = "whatsapp.template.queued"
RATE_LIMIT_FLOOR: Final = 30.0


@dataclass(frozen=True)
class TemplateIn:
    adaptation_id: UUID
    name: str
    language: str
    category: str


@dataclass(frozen=True)
class TemplateAttempt:
    status: str
    retry_after_seconds: float | None = None
    final: bool = False


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person submits templates")
    return ctx.user_id


def profile_of(row: IntegrationAccount) -> WhatsApp:
    found = integrations.connector_for(row.platform).profile.whatsapp
    if found is None:
        raise ProblemError(422, "not_whatsapp", "this account does not send WhatsApp messages")
    return found


async def account(session: AsyncSession, brand_id: UUID, account_id: UUID) -> IntegrationAccount:
    row = await integrations.get_account(session, brand_id, account_id)
    profile_of(row)
    return row


def _text(copy: dict[str, Any], name: str) -> str:
    value = copy.get(name)
    return value.strip() if isinstance(value, str) else ""


def components_of(adaptation: ChannelAdaptation) -> list[dict[str, Any]]:
    """The template's components from the adaptation's copy."""
    copy = dict(adaptation.copy)
    body = _text(copy, "text")
    if not body:
        raise ProblemError(422, "content_incomplete", "a template needs its text")
    header, footer = _text(copy, "header"), _text(copy, "footer")
    raw_buttons = copy.get("buttons") or []
    buttons = [b.strip() for b in raw_buttons if isinstance(b, str) and b.strip()]
    if any("{{" in t for t in (header, body, footer, *buttons)):
        raise ProblemError(
            422, "variables_not_built", "the product sends no variables: write the text whole"
        )
    return parse.components(header=header, body=body, footer=footer, buttons=buttons)


async def _adaptation(
    session: AsyncSession, brand_id: UUID, adaptation_id: UUID
) -> ChannelAdaptation:
    row = await adaptations.get(session, brand_id, adaptation_id)
    if row.channel != CHANNEL or row.format != FORMAT:
        raise ProblemError(422, "not_a_broadcast", "only a WhatsApp broadcast becomes a template")
    if row.status != "approved":
        raise ProblemError(409, "adaptation_not_approved", "only approved content is submitted")
    if not await creative_qa.passed(session, "channel_adaptation", row.id):
        raise ProblemError(409, "qa_not_passed", "the content's newest QA has not passed")
    if row.asset_version_ids:
        raise ProblemError(
            422,
            "media_not_built",
            "a header with an image, video or document is not built yet: use a text header",
        )
    return row


def attempt_key(row: WhatsAppTemplate, attempt: int) -> str:
    """The idempotency key of one attempt's gateway request."""
    return f"whatsapp-template:{row.id}:{attempt}"


async def _ask(
    session: AsyncSession,
    person: OrgContext,
    row: WhatsAppTemplate,
    account_row: IntegrationAccount,
) -> ActionRequest:
    """One gateway request for the next attempt, asked as the person who submitted it."""
    submitted = await gateway.submit(
        session,
        person,
        gateway.ActionRequestIn(
            brand_id=row.brand_id,
            action_type=ACTION,
            department=DEPARTMENT,
            idempotency_key=attempt_key(row, row.attempts + 1),
            payload={
                "template_id": str(row.id),
                "name": row.name,
                "language": row.language,
                "category": row.category,
                "components": list(row.components),
            },
            channel=CHANNEL,
            target_ref={
                "whatsapp_template_id": str(row.id),
                "integration_account_id": str(account_row.id),
                "platform": account_row.platform,
            },
        ),
        gateway.user_requester(person),
        integrations=integrations.AccountIntegrations(),
    )
    row.action_request_id = submitted.request.id
    return submitted.request


async def _request(
    session: AsyncSession, row: WhatsAppTemplate, account_row: IntegrationAccount
) -> ActionRequest | ProblemError:
    """The newest request while it has not been executed, otherwise a new one asked as the
    person who submitted it, with their permissions as they are now."""
    if row.action_request_id is not None:
        current = await session.get(ActionRequest, row.action_request_id)
        used = await session.scalar(
            select(ActionExecution.id).where(
                ActionExecution.action_request_id == row.action_request_id
            )
        )
        if current is not None and used is None:
            return current
    assert row.requested_by is not None  # noqa: S101 (sent_by_a_person)
    try:
        person = await iam.context_for(session, row.organization_id, row.requested_by)
    except ProblemError:
        return ProblemError(
            409, "requester_gone", "the person who submitted it is no longer a member"
        )
    return await _ask(session, person, row, account_row)


async def event(
    session: AsyncSession, ctx: OrgContext, row: WhatsAppTemplate, kind: str, **data: object
) -> None:
    body: dict[str, Any] = {
        "status": row.status,
        "name": row.name,
        "language": row.language,
        "integration_account_id": str(row.integration_account_id),
        "reason": row.reason,
        **data,
    }
    await audit.record(session, ctx, kind, "whatsapp_template", row.id, body)
    await outbox.emit(session, ctx, kind, "whatsapp_template", row.id, body, brand_id=row.brand_id)


async def submit(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, account_id: UUID, body: TemplateIn
) -> WhatsAppTemplate:
    """Makes the template from the adaptation and asks the gateway to submit it."""
    user = _person(ctx)
    adaptation = await _adaptation(session, brand_id, body.adaptation_id)
    row_account = await account(session, brand_id, account_id)
    whatsapp = profile_of(row_account)
    if row_account.status != "connected":
        raise ProblemError(
            409,
            "account_not_connected",
            f"the {row_account.display_name} account is {row_account.status}",
        )
    if adaptation.data_realm == "demo" and row_account.data_realm != "demo":
        raise ProblemError(
            422, "realm_mismatch", "content made on demo data goes only to a demo account"
        )
    name, language = body.name.strip(), body.language.strip()
    if not parse.NAME.match(name):
        raise ProblemError(
            422, "invalid_name", "a template name is lower-case letters, digits and _ (512 at most)"
        )
    if not parse.LANGUAGE.match(language):
        raise ProblemError(422, "invalid_language", "a language looks like en, en_US or hi")
    if body.category not in whatsapp.template_categories:
        raise ProblemError(
            422,
            "invalid_category",
            f"templates are submitted as {' or '.join(whatsapp.template_categories).lower()}",
        )
    taken = await session.scalar(
        select(WhatsAppTemplate.id).where(
            WhatsAppTemplate.integration_account_id == row_account.id,
            WhatsAppTemplate.name == name,
            WhatsAppTemplate.language == language,
            WhatsAppTemplate.status != "failed",
        )
    )
    if taken is not None:
        raise ProblemError(
            409, "template_exists", f"the account has a template {name} in {language}"
        )
    parts = components_of(adaptation)
    row = WhatsAppTemplate(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        integration_account_id=row_account.id,
        adaptation_id=adaptation.id,
        name=name,
        language=language,
        category=body.category,
        components=parts,
        status="queued",
        requested_by=user,
        requested_at=datetime.now(UTC),
        data_realm="demo" if row_account.data_realm == "demo" else adaptation.data_realm,
    )
    session.add(row)
    await session.flush()
    asked = await _ask(session, ctx, row, row_account)
    if asked.decision == "deny":
        reasons = "; ".join(str(r.get("message")) for r in asked.reasons)
        row.status = "failed"
        row.reason = f"Your controls stopped it: {reasons}"[:1000]
        await session.flush()
        await event(session, ctx, row, "whatsapp.template.failed")
        return row
    row.status = "queued" if asked.decision == "allow" else "awaiting_approval"
    await session.flush()
    await event(session, ctx, row, QUEUED, adaptation_id=str(adaptation.id))
    return row


async def get(session: AsyncSession, brand_id: UUID, template_id: UUID) -> WhatsAppTemplate:
    row = await session.get(WhatsAppTemplate, template_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("WhatsApp template")
    return row


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    account_id: UUID | None = None,
    adaptation_id: UUID | None = None,
    status: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[WhatsAppTemplate]:
    """Newest first."""
    query = select(WhatsAppTemplate).where(WhatsAppTemplate.brand_id == brand_id)
    if account_id is not None:
        query = query.where(WhatsAppTemplate.integration_account_id == account_id)
    if adaptation_id is not None:
        query = query.where(WhatsAppTemplate.adaptation_id == adaptation_id)
    if status is not None:
        query = query.where(WhatsAppTemplate.status == status)
    rows = await session.scalars(
        query.order_by(WhatsAppTemplate.created_at.desc(), WhatsAppTemplate.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows)


def sendable(row: WhatsAppTemplate) -> bool:
    """Only a template Meta approved is ever sent."""
    return row.status == "approved"


# Submitting (the WhatsAppTemplate workflow's attempts).


def _final(row: WhatsAppTemplate) -> TemplateAttempt:
    return TemplateAttempt(row.status, final=row.status not in IN_FLIGHT)


async def _set(
    session: AsyncSession, ctx: OrgContext, row: WhatsAppTemplate, status: str, reason: str | None
) -> None:
    row.status = status
    row.reason = reason[:1000] if reason else None
    await session.flush()
    await event(session, ctx, row, f"whatsapp.template.{status}")


async def _approval(session: AsyncSession, asked: ActionRequest) -> tuple[str, Approval | None]:
    """ready (with the approval, if one was needed), waiting, or the approval's status."""
    if asked.decision == "allow":
        return "ready", None
    if asked.decision != "needs_approval":
        return "refused", None
    found = await approvals.for_request(session, asked.id)
    status = approvals.effective_status(found) if found is not None else "missing"
    if status == "approved":
        return "ready", found
    if status == "pending":
        return "waiting", None
    return status, None


def _wait(problem: ProblemError) -> float:
    detail = problem.detail if isinstance(problem.detail, dict) else {}
    return max(float(detail.get("retry_after_seconds", RATE_LIMIT_FLOOR)), 1.0)


async def attempt(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    template_id: UUID,
    limiter: RateLimiter | None = None,
    *,
    steps: bool = False,
) -> TemplateAttempt:
    """One attempt to submit a queued template through the connector worker. With ``steps``
    (a ``stepped_session``, as the worker runs it) the submit is committed as begun before
    Meta is called: a worker that dies mid-call leaves it unknown, and the next attempt
    looks for it in the account before submitting again (t5-02)."""
    row = await session.get(WhatsAppTemplate, template_id, with_for_update=True)
    if row is None:
        return TemplateAttempt("missing", final=True)
    if row.status not in IN_FLIGHT:
        return _final(row)
    account_row = await session.get(IntegrationAccount, row.integration_account_id)
    assert account_row is not None  # noqa: S101 (FK)
    if account_row.status != "connected":
        await _set(
            session,
            ctx,
            row,
            "failed",
            f"The {account_row.display_name} account is {account_row.status}: reconnect it, "
            "then submit it again.",
        )
        return _final(row)
    asked = await _request(session, row, account_row)
    if isinstance(asked, ProblemError):
        await _set(session, ctx, row, "failed", asked.title)
        return _final(row)
    if asked.decision == "deny":
        reasons = "; ".join(str(r.get("message")) for r in asked.reasons)
        await _set(session, ctx, row, "failed", f"Your controls stopped it: {reasons}")
        return _final(row)
    state, approval = await _approval(session, asked)
    if state == "waiting":
        if row.status != "awaiting_approval":
            await _set(session, ctx, row, "awaiting_approval", None)
        return TemplateAttempt(row.status)
    if state != "ready":
        await _set(session, ctx, row, "failed", f"The approval was {state}.")
        return _final(row)
    token = execution.issue(tokens.key, ctx, asked, tokens.ttl_seconds, approval)
    try:
        done = await worker.execute(
            session,
            ctx,
            store,
            tokens,
            token,
            limiter,
            account_id=account_row.id,
            reconcile=row.attempts > 0,
            steps=steps,
        )
    except ProblemError as problem:
        if problem.status == 429:
            return TemplateAttempt(row.status, retry_after_seconds=_wait(problem))
        await _set(session, ctx, row, "failed", problem.title)
        return _final(row)
    executed = done.execution
    row.attempts += 1
    if executed.status == "succeeded" and executed.platform_ref:
        row.platform_ref = executed.platform_ref
        row.platform_status = "PENDING"
        await _set(session, ctx, row, "pending", None)
        return _final(row)
    if executed.status == "failed":
        error = executed.error or "Meta refused it"
        if error == "credential expired":
            await _set(
                session,
                ctx,
                row,
                "failed",
                f"The {account_row.display_name} sign-in expired: reconnect it, then submit "
                "it again.",
            )
            return _final(row)
        if error.startswith("rate limited") and row.attempts < MAX_SUBMIT_ATTEMPTS:
            await session.flush()
            return TemplateAttempt(row.status, retry_after_seconds=RATE_LIMIT_FLOOR)
        await _set(session, ctx, row, "failed", f"Meta refused it: {error}")
        return _final(row)
    reason = f"Outcome unknown: {executed.error or 'no answer'}."
    if row.attempts >= MAX_SUBMIT_ATTEMPTS:
        await _set(
            session,
            ctx,
            row,
            "failed",
            f"{reason} Stopped after {MAX_SUBMIT_ATTEMPTS} attempts: look for it in WhatsApp "
            "Manager.",
        )
        return _final(row)
    if row.status != "unknown":
        await _set(session, ctx, row, "unknown", reason)
    return TemplateAttempt(row.status, retry_after_seconds=RATE_LIMIT_FLOOR)


async def gave_up(session: AsyncSession, ctx: OrgContext, template_id: UUID) -> TemplateAttempt:
    """Its workflow stopped trying after a long outage (t5-01): the submission ends failed,
    saying whether Meta may have it, so it is never left "in progress"."""
    row = await session.get(WhatsAppTemplate, template_id, with_for_update=True)
    if row is None:
        return TemplateAttempt("missing", final=True)
    if row.status not in IN_FLIGHT:
        return _final(row)
    gone = await worker.may_have_gone(session, row.action_request_id)
    await _set(session, ctx, row, "failed", worker.GAVE_UP_UNKNOWN if gone else worker.GAVE_UP)
    return _final(row)


async def check(session: AsyncSession, template_id: UUID) -> TemplateAttempt:
    row = await session.get(WhatsAppTemplate, template_id)
    if row is None:
        return TemplateAttempt("missing", final=True)
    return _final(row)


# Meta's review, from the account's sync.


@dataclass
class Mirrored:
    added: int = 0
    changed: int = 0
    deleted: int = 0


async def mirror(
    session: AsyncSession,
    ctx: OrgContext,
    account_row: IntegrationAccount,
    reads: tuple[TemplateRead, ...],
) -> Mirrored:
    """Every template of the account as Meta lists it now (the whole list)."""
    now = datetime.now(UTC)
    rows = list(
        await session.scalars(
            select(WhatsAppTemplate)
            .where(WhatsAppTemplate.integration_account_id == account_row.id)
            .with_for_update()
        )
    )
    by_ref = {r.platform_ref: r for r in rows if r.platform_ref}
    by_name = {(r.name, r.language): r for r in rows if r.status != "failed"}
    out = Mirrored()
    seen: set[UUID] = set()
    for read in reads:
        row = by_ref.get(read.ref) or by_name.get((read.name, read.language))
        if row is None:
            if not parse.NAME.match(read.name):
                continue
            row = WhatsAppTemplate(
                id=uuid7(),
                organization_id=ctx.org_id,
                brand_id=account_row.brand_id,
                integration_account_id=account_row.id,
                name=read.name,
                language=read.language,
                category=read.category if read.category in CATEGORIES else "UTILITY",
                components=[dict(c) for c in read.components],
                status=read.status,
                platform_status=read.platform_status,
                platform_ref=read.ref,
                reason=read.reason,
                read_at=now,
                data_realm=account_row.data_realm,
            )
            session.add(row)
            await session.flush()
            seen.add(row.id)
            out.added += 1
            await event(session, ctx, row, "whatsapp.template.mirrored")
            continue
        seen.add(row.id)
        before = row.status
        row.platform_ref = read.ref
        row.platform_status = read.platform_status
        row.components = [dict(c) for c in read.components]
        row.read_at = now
        row.reason = read.reason
        row.status = read.status
        if read.category in CATEGORIES:
            row.category = read.category
        await session.flush()
        if before != row.status:
            out.changed += 1
            await event(session, ctx, row, f"whatsapp.template.{row.status}", before=before)
    for row in rows:
        if row.id in seen or row.status not in REVIEWED or row.status == "deleted":
            continue
        before = row.status
        row.status = "deleted"
        row.platform_status = None
        row.reason = "No longer listed by WhatsApp."
        row.read_at = now
        await session.flush()
        out.deleted += 1
        await event(session, ctx, row, "whatsapp.template.deleted", before=before)
    return out
