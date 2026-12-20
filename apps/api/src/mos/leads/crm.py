"""Send scored leads to the brand's CRM (growth backlog EG.5 part 2).

A person picks the brand's HubSpot or Zoho CRM account and the lowest score to send. The
sync takes the highest-scored contacts (at most 100) who have an email address the brand
may email now: a recorded opt-in and not suppressed (constraint: consent first). It goes
out only as one ``integration.crm_sync`` action through the Action Gateway, asked as that
person with their permissions when it is sent; the CRM sync workflow has the connector
worker write it with a single-use execution token. A contact counts as synced only when the
CRM answers with its id for that contact (constraint 9). Addresses reach the connector for
the one call and are never in the request or the audit log.

Each attempt is its own gateway request (``crm-sync:<id>:<n>``). An upsert matches by
email, so after an answer was lost the contacts still unsettled are sent again; a contact
the CRM refused is not. Consent is checked again at send time.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import CrmRecord
from mos.contacts import service as contacts
from mos.contacts.models import Contact
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.governance import approvals, execution
from mos.governance import service as gateway
from mos.governance.models import ActionExecution, ActionRequest, Approval
from mos.iam import service as iam
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.leads import service as leads
from mos.leads.models import MAX_ATTEMPTS, MAX_RECORDS, SYNC_FINAL, CrmSync, CrmSyncRecord
from mos.leads.scoring import RULE
from mos.outbox import service as outbox

ACTION = "integration.crm_sync"
DEPARTMENT = "analytics"
EMAIL = "email"
RATE_LIMIT_FLOOR = 30.0
NO_CONSENT = "No longer agrees to email from the brand, so not sent."


@dataclass(frozen=True)
class Requested:
    sync: CrmSync
    created: bool


@dataclass(frozen=True)
class Attempt:
    status: str
    retry_after_seconds: float | None = None
    final: bool = False


def attempt_key(row: CrmSync, n: int) -> str:
    return f"crm-sync:{row.id}:{n}"


async def _event(session: AsyncSession, ctx: OrgContext, row: CrmSync, event: str) -> None:
    body = {
        "platform": row.platform,
        "status": row.status,
        "records": row.records,
        "synced": row.synced,
        "failed": row.failed,
        "attempts": row.attempts,
        "reason": row.reason,
    }
    await audit.record(session, ctx, event, "crm_sync", row.id, body)
    await outbox.emit(session, ctx, event, "crm_sync", row.id, body, brand_id=row.brand_id)


async def _reachable(session: AsyncSession, rows: list[Contact]) -> set[UUID]:
    state = await contacts.states(session, rows)
    return {c.id for c in rows if state[c.id][EMAIL].reachable}


async def request(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    account_id: UUID,
    min_score: int,
    idempotency_key: str,
    *,
    order_key: bytes | None = None,
) -> Requested:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person sends leads to the CRM")
    existing = await session.scalar(
        select(CrmSync).where(CrmSync.idempotency_key == idempotency_key)
    )
    if existing is not None:
        same = (existing.brand_id, existing.integration_account_id, existing.min_score)
        if same != (brand_id, account_id, min_score):
            raise ProblemError(409, "idempotency_conflict", "this key was used for another sync")
        return Requested(existing, created=False)
    account = await session.get(IntegrationAccount, account_id)
    if account is None or account.brand_id != brand_id:
        raise not_found("integration account")
    if ACTION not in integrations.connector_for(account.platform).profile.actions:
        raise ProblemError(422, "not_a_crm", f"{account.display_name} is not a CRM")
    if account.status != "connected":
        raise ProblemError(
            409,
            "integration_not_connected",
            f"the {account.display_name} account is {account.status}: reconnect it first",
        )
    waiting = await session.scalar(
        select(CrmSync.id).where(
            CrmSync.integration_account_id == account.id, CrmSync.status.not_in(SYNC_FINAL)
        )
    )
    if waiting is not None:
        raise ProblemError(409, "sync_in_progress", "a sync to this CRM is on its way")
    now = datetime.now(UTC)
    ranked = [
        lead
        for lead in await leads.ranked(
            session, brand_id, now, leads.MAX_LISTED, order_key=order_key
        )
        if (lead.score.value or 0) >= min_score
        and lead.contact.email is not None
        # Demo contacts go only to a demo CRM, live ones only to a live CRM.
        and lead.contact.data_realm == account.data_realm
    ]
    allowed = await _reachable(session, [lead.contact for lead in ranked])
    chosen = [lead for lead in ranked if lead.contact.id in allowed][:MAX_RECORDS]
    if not chosen:
        raise ProblemError(
            409,
            "no_leads_to_sync",
            "no contact with this score or more has an email address they agreed to",
        )
    row = CrmSync(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        integration_account_id=account.id,
        platform=account.platform,
        rule=RULE,
        min_score=min_score,
        records=len(chosen),
        synced=0,
        failed=0,
        status="queued",
        idempotency_key=idempotency_key,
        attempts=0,
        data_realm=account.data_realm,
        requested_by=ctx.user_id,
    )
    session.add(row)
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError:
        raise ProblemError(409, "idempotency_conflict", "this key is in use") from None
    for lead in chosen:
        assert lead.score.value is not None  # noqa: S101 (ranked keeps scored leads)
        assert lead.score.band is not None  # noqa: S101
        session.add(
            CrmSyncRecord(
                id=uuid7(),
                organization_id=ctx.org_id,
                brand_id=brand_id,
                sync_id=row.id,
                contact_id=lead.contact.id,
                score=lead.score.value,
                band=lead.score.band,
                status="pending",
            )
        )
    await session.flush()
    await _event(session, ctx, row, "leads.crm_sync.requested")
    return Requested(row, created=True)


async def listed(session: AsyncSession, brand_id: UUID, limit: int = 50) -> list[CrmSync]:
    return list(
        await session.scalars(
            select(CrmSync)
            .where(CrmSync.brand_id == brand_id)
            .order_by(CrmSync.created_at.desc(), CrmSync.id.desc())
            .limit(limit)
        )
    )


async def get(session: AsyncSession, brand_id: UUID, sync_id: UUID) -> CrmSync:
    row = await session.get(CrmSync, sync_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("CRM sync")
    return row


async def records(session: AsyncSession, row: CrmSync) -> list[CrmSyncRecord]:
    return list(
        await session.scalars(
            select(CrmSyncRecord)
            .where(CrmSyncRecord.sync_id == row.id)
            .order_by(CrmSyncRecord.score.desc(), CrmSyncRecord.contact_id)
        )
    )


# --- sending (the CRM sync workflow) ---------------------------------------------------------


async def _set(
    session: AsyncSession, ctx: OrgContext, row: CrmSync, status: str, reason: str | None
) -> None:
    row.status = status
    row.reason = reason[:1000] if reason else None
    await session.flush()
    await _event(session, ctx, row, f"leads.crm_sync.{status}")


async def _approval(session: AsyncSession, asked: ActionRequest) -> tuple[str, Approval | None]:
    if asked.decision == "allow":
        return "ready", None
    found = await approvals.for_request(session, asked.id)
    status = approvals.effective_status(found) if found is not None else "missing"
    if status == "approved":
        return "ready", found
    if status == "pending":
        return "waiting", None
    return status, None


async def _gateway_request(
    session: AsyncSession, row: CrmSync, account: IntegrationAccount, open_ids: list[UUID]
) -> ActionRequest | ProblemError:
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
        return ProblemError(409, "requester_gone", "the person who asked is no longer a member")
    submitted = await gateway.submit(
        session,
        person,
        gateway.ActionRequestIn(
            brand_id=row.brand_id,
            action_type=ACTION,
            department=DEPARTMENT,
            idempotency_key=attempt_key(row, row.attempts + 1),
            payload={
                "sync_id": str(row.id),
                "rule": row.rule,
                "min_score": row.min_score,
                # Contact ids only: addresses never enter the request.
                "contact_ids": [str(i) for i in open_ids],
            },
            channel="crm",
            target_ref={"integration_account_id": str(account.id), "platform": account.platform},
        ),
        gateway.user_requester(person),
        integrations=integrations.AccountIntegrations(),
    )
    row.action_request_id = submitted.request.id
    return submitted.request


async def _open(session: AsyncSession, row: CrmSync) -> list[CrmSyncRecord]:
    return [r for r in await records(session, row) if r.status in ("pending", "unknown")]


async def _settle(session: AsyncSession, ctx: OrgContext, row: CrmSync) -> Attempt:
    found = await records(session, row)
    row.synced = sum(r.status == "synced" for r in found)
    row.failed = sum(r.status == "failed" for r in found)
    unsettled = sum(r.status in ("pending", "unknown") for r in found)
    if unsettled:
        reason = f"The CRM did not answer for {unsettled} of {row.records} contacts."
        await _set(session, ctx, row, "unknown", reason)
        final = row.attempts >= MAX_ATTEMPTS
        return Attempt(row.status, None if final else RATE_LIMIT_FLOOR, final)
    row.verified_at = datetime.now(UTC) if row.synced else None
    if row.synced == row.records:
        await _set(session, ctx, row, "done", None)
    elif row.synced:
        await _set(session, ctx, row, "partial", f"{row.failed} of {row.records} not synced.")
    else:
        await _set(session, ctx, row, "failed", "The CRM took none of the contacts.")
    return Attempt(row.status, final=True)


async def attempt(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    sync_id: UUID,
    limiter: RateLimiter | None = None,
) -> Attempt:
    row = await session.get(CrmSync, sync_id, with_for_update=True)
    if row is None:
        return Attempt("missing", final=True)
    if row.status in SYNC_FINAL or (row.status == "unknown" and row.attempts >= MAX_ATTEMPTS):
        return Attempt(row.status, final=True)
    account = await session.get(IntegrationAccount, row.integration_account_id)
    assert account is not None  # noqa: S101 (composite FK)
    if row.status == "awaiting_approval" and row.action_request_id is not None:
        asked = await session.get(ActionRequest, row.action_request_id)
        assert asked is not None  # noqa: S101 (FK)
        state, _ = await _approval(session, asked)
        if state == "waiting":
            return Attempt(row.status)
        if state != "ready":
            await _set(session, ctx, row, "failed", f"The approval was {state}.")
            return Attempt(row.status, final=True)
    if account.status != "connected":
        await _set(
            session,
            ctx,
            row,
            "failed",
            f"The {account.display_name} account is {account.status}: reconnect it, then send "
            "the leads again.",
        )
        return Attempt(row.status, final=True)
    # Consent again, now: a contact who stopped agreeing is not sent.
    pending = await _open(session, row)
    people = {
        c.id: c
        for c in await session.scalars(
            select(Contact).where(Contact.id.in_([r.contact_id for r in pending]))
        )
    }
    allowed = await _reachable(session, list(people.values()))
    for r in pending:
        contact = people.get(r.contact_id)
        if contact is None or contact.email is None or contact.id not in allowed:
            r.status, r.error = "failed", NO_CONSENT
    pending = [r for r in pending if r.status != "failed"]
    if not pending:
        return await _settle(session, ctx, row)
    asked_now = await _gateway_request(session, row, account, [r.contact_id for r in pending])
    if isinstance(asked_now, ProblemError):
        await _set(session, ctx, row, "failed", asked_now.title)
        return Attempt(row.status, final=True)
    if asked_now.decision == "deny":
        reasons = "; ".join(str(r.get("message")) for r in asked_now.reasons)
        await _set(session, ctx, row, "failed", f"Your controls stopped it: {reasons}")
        return Attempt(row.status, final=True)
    state, approval = await _approval(session, asked_now)
    if state == "waiting":
        if row.status != "awaiting_approval":
            await _set(session, ctx, row, "awaiting_approval", None)
        return Attempt(row.status)
    if state != "ready":
        await _set(session, ctx, row, "failed", f"The approval was {state}.")
        return Attempt(row.status, final=True)
    token = execution.issue(tokens.key, ctx, asked_now, tokens.ttl_seconds, approval)
    batch = tuple(
        CrmRecord(
            key=str(r.contact_id),
            email=people[r.contact_id].email or "",
            name=people[r.contact_id].name,
            phone=people[r.contact_id].phone,
            lead_score=r.score,
            band=r.band,
        )
        for r in pending
    )
    try:
        sent = await worker.upsert_contacts(
            session, ctx, store, tokens, token, limiter, account_id=account.id, records=batch
        )
    except ProblemError as problem:
        if problem.status == 429:
            detail = problem.detail if isinstance(problem.detail, dict) else {}
            wait = float(detail.get("retry_after_seconds", RATE_LIMIT_FLOOR))
            return Attempt(row.status, retry_after_seconds=max(wait, 1.0))
        await _set(session, ctx, row, "failed", problem.title)
        return Attempt(row.status, final=True)
    row.attempts += 1
    if not sent.results:
        await _set(
            session,
            ctx,
            row,
            "failed",
            f"The CRM refused it: {sent.execution.error or 'no reason given'}",
        )
        return Attempt(row.status, final=True)
    by_key = {r.key: r for r in sent.results}
    for r in pending:
        answer = by_key.get(str(r.contact_id))
        if answer is None or answer.status in ("unknown", "unsent"):
            r.status = "unknown"
        elif answer.status == "sent" and answer.provider_ref:
            r.status, r.crm_ref, r.error = "synced", answer.provider_ref, None
        else:
            r.status, r.error = "failed", (answer.error or "refused")[:500]
    await session.flush()
    return await _settle(session, ctx, row)


async def check(session: AsyncSession, sync_id: UUID) -> Attempt:
    row = await session.get(CrmSync, sync_id)
    if row is None:
        return Attempt("missing", final=True)
    final = row.status in SYNC_FINAL or (row.status == "unknown" and row.attempts >= MAX_ATTEMPTS)
    return Attempt(row.status, final=final)
