"""Execution tokens: the only way an allowed action reaches a connector
(SECURITY_AND_GOVERNANCE.md §3 step 8, CLAUDE.md constraint 2).

On ``allow``, or ``needs_approval`` once a person approved that payload, the gateway issues
a signed token bound to the organization, the action request and its payload hash, valid for
a few minutes. The connector worker redeems it: the signature, expiry, decision, approval and
pause state are checked again, and a row in ``action_execution`` makes the token single-use.
Only ``redeem`` builds an ``ApprovedAction`` (a Semgrep rule enforces this).

A batched action type (``catalog.ActionType.batched``: email.send, whatsapp.broadcast) is
decided once and executed in batches: each batch has its own token (``v2``, bound to the
batch number too) and its own ``action_execution`` row, so each is single-use, and the
decision, approval, suspension and pauses are checked again before every batch.
"""

import base64
import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.budget import ledger
from mos.connectors.sdk import ApprovedAction, ExecutionResult, Verification
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.governance import approvals
from mos.governance.catalog import ACTION_TYPES
from mos.governance.models import ActionExecution, ActionRequest, Approval
from mos.governance.service import covering_pause, suspended

VERSION = "v1"
BATCH_VERSION = "v2"


def _now() -> int:
    return int(datetime.now(UTC).timestamp())


def _signature(
    key: bytes, org_id: UUID, request: ActionRequest, expires: int, batch: int = 0
) -> str:
    if batch:
        message = (
            f"{BATCH_VERSION}|{org_id}|{request.id}|{request.payload_hash}|{batch}|{expires}"
        ).encode()
    else:
        message = f"{VERSION}|{org_id}|{request.id}|{request.payload_hash}|{expires}".encode()
    digest = hmac.new(key, message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def _batched(request: ActionRequest) -> bool:
    action = ACTION_TYPES.get(request.action_type)
    return action is not None and action.batched


def issue(
    key: bytes,
    ctx: OrgContext,
    request: ActionRequest,
    ttl_seconds: int,
    approval: Approval | None = None,
    *,
    batch: int = 0,
) -> str:
    """A token for an ``allow`` decision, or for ``needs_approval`` with its approved
    approval (``approvals.authorize`` returns both after checking the content). ``batch``
    (from 1) only for a batched action type."""
    problem = approvals.refusal(request, approval)
    if problem is not None:
        raise problem
    if batch < 0 or (batch > 0) != _batched(request):
        raise ProblemError(
            409, "batch_mismatch", f"{request.action_type} is not sent in batches like this"
        )
    expires = _now() + ttl_seconds
    signature = _signature(key, ctx.org_id, request, expires, batch)
    if batch:
        return f"{BATCH_VERSION}.{request.id}.{batch}.{expires}.{signature}"
    return f"{VERSION}.{request.id}.{expires}.{signature}"


def request_id_of(token: str) -> UUID | None:
    """The action request a token names, without checking it (to find its account)."""
    parts = token.split(".")
    try:
        if parts[0] == VERSION and len(parts) == 4:
            return UUID(parts[1])
        if parts[0] == BATCH_VERSION and len(parts) == 5:
            return UUID(parts[1])
    except ValueError:
        return None
    return None


def _invalid() -> ProblemError:
    return ProblemError(403, "token_invalid", "execution token is not valid")


@dataclass(frozen=True)
class Redeemed:
    action: ApprovedAction
    execution: ActionExecution
    request: ActionRequest


async def redeem(
    session: AsyncSession, ctx: OrgContext, key: bytes, token: str, *, now: int | None = None
) -> Redeemed:
    parts = token.split(".")
    try:
        if parts[0] == VERSION and len(parts) == 4:
            batch = 0
            _, request_id, expires_text, signature = parts
        elif parts[0] == BATCH_VERSION and len(parts) == 5:
            _, request_id, batch_text, expires_text, signature = parts
            batch = int(batch_text)
            if batch < 1:
                raise ValueError
        else:
            raise ValueError
        request_uuid, expires = UUID(request_id), int(expires_text)
    except ValueError:
        raise _invalid() from None
    request = await session.get(ActionRequest, request_uuid)
    # Another organization's request is invisible here (RLS), so it fails like a bad token.
    if request is None:
        raise _invalid()
    expected = _signature(key, ctx.org_id, request, expires, batch)
    if not hmac.compare_digest(expected, signature):
        raise _invalid()
    if (batch > 0) != _batched(request):
        raise _invalid()
    if expires < (now if now is not None else _now()):
        raise ProblemError(403, "token_expired", "execution token has expired")
    if request.decision == "deny":
        raise _invalid()
    if request.decision != "allow":
        # Locked, so a void or an expiry cannot pass this check halfway.
        approval = await approvals.for_request(session, request.id, lock=True)
        problem = approvals.refusal(request, approval)
        if problem is not None:
            raise problem
    # A suspension or a pause that came after the decision still stops the action, but a
    # safety action, which only stops something (ads.pause).
    action_type = ACTION_TYPES.get(request.action_type)
    safety = action_type is not None and action_type.safety
    if not safety and await suspended(session, ctx.org_id):
        raise ProblemError(
            409, "organization_suspended", "the organization is suspended by the platform"
        )
    paused_at = (
        None
        if safety
        else await covering_pause(
            session,
            request.brand_id,
            request.department,
            request.channel,
            request.target_ref.get("campaign_id") and str(request.target_ref["campaign_id"]),
        )
    )
    if paused_at is not None:
        raise ProblemError(409, "paused", f"actions are paused at {paused_at} scope")
    # Money may move from the first call: a spend's holds become committed before it runs,
    # and a hold that expired or was released stops it (backlog 7.1.2).
    if (
        action_type is not None
        and action_type.spends
        and not await ledger.commit(session, request.id)
    ):
        raise ProblemError(
            409, "budget_hold_expired", "the budget hold for this spend lapsed; ask again"
        )

    execution_id = await session.scalar(
        insert(ActionExecution)
        .values(
            organization_id=ctx.org_id,
            action_request_id=request.id,
            batch=batch,
            status="executing",
            started_by_type=ctx.actor_type,
            started_by_ref=str(ctx.actor_id) if ctx.actor_id else None,
        )
        .on_conflict_do_nothing(index_elements=["action_request_id", "batch"])
        .returning(ActionExecution.id)
    )
    if execution_id is None:
        raise ProblemError(409, "token_used", "this action was already executed")
    execution = await session.get(ActionExecution, execution_id)
    assert execution is not None  # noqa: S101 (inserted above)
    action = ApprovedAction(
        action_request_id=request.id,
        action_type=request.action_type,
        payload=dict(request.payload),
        payload_hash=request.payload_hash,
        idempotency_key=(
            f"{request.idempotency_key}:batch:{batch}" if batch else request.idempotency_key
        ),
        batch=batch,
    )
    return Redeemed(action, execution, request)


async def record(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    redeemed: Redeemed,
    result: ExecutionResult,
    verification: Verification | None,
) -> ActionExecution:
    """Store the platform's answer unchanged and the verification. An action counts as done
    only when it succeeded and was verified."""
    execution = redeemed.execution
    if execution.status != "executing":
        raise ProblemError(409, "already_recorded", "this execution already has a result")
    if result.raw:
        key = f"org/{ctx.org_id}/actions/{redeemed.request.id}/{execution.id}.raw"
        await store.put_once(key, result.raw, "application/octet-stream")
        execution.raw_storage_key = key
        execution.raw_sha256 = hashlib.sha256(result.raw).hexdigest()
    execution.status = result.status
    execution.platform_ref = result.platform_ref
    execution.error = result.error
    if verification is not None:
        execution.verified = verification.verified
        execution.verification_detail = verification.detail
    elif result.status == "succeeded":
        execution.verified = False
        execution.verification_detail = "not verified"
    execution.finished_at = datetime.now(UTC)
    await session.flush()
    await _reserved(session, redeemed.request, execution.batch, result)
    await audit.record(
        session,
        ctx,
        "governance.action.executed",
        "action_execution",
        execution.id,
        {
            "action_request_id": str(redeemed.request.id),
            "action_type": redeemed.request.action_type,
            "status": execution.status,
            "verified": execution.verified,
            "platform_ref": execution.platform_ref,
            **({"batch": execution.batch} if execution.batch else {}),
        },
    )
    return execution


async def _reserved(
    session: AsyncSession, request: ActionRequest, batch: int, result: ExecutionResult
) -> None:
    """What a known outcome means for the request's budget holds."""
    kind = ACTION_TYPES.get(request.action_type)
    if kind is None or not kind.spends:
        return
    if result.status == "failed" and batch == 0:
        # Nothing was spent: the platform refused. An unknown outcome keeps its commitment.
        await ledger.release(session, request.id, "failed")
    if result.status == "succeeded":
        # It ran: a budget change it held replaces the campaign's earlier reservations for
        # certain (7.4.3).
        await ledger.applied(session, request.id)
    if result.status == "succeeded" and result.platform_ref and not kind.batched:
        # The campaign the holds are for, so its spend counts against them (7.1.3).
        await ledger.link(session, request.id, result.platform_ref)


def sent_action(request: ActionRequest, execution: ActionExecution) -> ApprovedAction:
    """The action an already redeemed execution sent, rebuilt only to read the platform for
    what it made (an unknown outcome looked up before anything is asked again). Nothing is
    sent with it: sending still needs an execution token redeemed above."""
    if execution.action_request_id != request.id or execution.organization_id != (
        request.organization_id
    ):
        raise ValueError("the execution is not this request's")
    batch = execution.batch
    return ApprovedAction(
        action_request_id=request.id,
        action_type=request.action_type,
        payload=dict(request.payload),
        payload_hash=request.payload_hash,
        idempotency_key=(
            f"{request.idempotency_key}:batch:{batch}" if batch else request.idempotency_key
        ),
        batch=batch,
    )


async def settle(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    execution_id: UUID,
    result: ExecutionResult,
    verification: Verification | None,
) -> ActionExecution:
    """An ``unknown`` outcome found out later by reading the platform (backlog 7.4.2): the
    engine read it before asking the gateway again, so a lost answer is never sent twice
    and its budget hold is never held twice. ``failed`` means the platform has nothing it
    made: the hold is freed. Only an unknown outcome is settled, once."""
    if result.status == "unknown":
        raise ValueError("a settled outcome is known")
    execution = await session.get(ActionExecution, execution_id, with_for_update=True)
    if execution is None:
        raise ProblemError(404, "not_found", "no such execution")
    if execution.status != "unknown":
        raise ProblemError(409, "already_recorded", f"this execution is {execution.status}")
    request = await session.get(ActionRequest, execution.action_request_id)
    assert request is not None  # noqa: S101 (FK)
    if result.raw:
        key = f"org/{ctx.org_id}/actions/{request.id}/{execution.id}.settled.raw"
        await store.put_once(key, result.raw, "application/octet-stream")
        execution.raw_storage_key = key
        execution.raw_sha256 = hashlib.sha256(result.raw).hexdigest()
    before = execution.error
    execution.status = result.status
    execution.platform_ref = result.platform_ref
    execution.error = result.error
    if result.status == "succeeded":
        execution.verified = verification.verified if verification is not None else False
        execution.verification_detail = (
            verification.detail if verification is not None else "not verified"
        )
    await session.flush()
    await _reserved(session, request, execution.batch, result)
    await audit.record(
        session,
        ctx,
        "governance.action.settled",
        "action_execution",
        execution.id,
        {
            "action_request_id": str(request.id),
            "action_type": request.action_type,
            "status": execution.status,
            "verified": execution.verified,
            "platform_ref": execution.platform_ref,
            "was": before,
        },
    )
    return execution
