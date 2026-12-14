"""Execution tokens: the only way an allowed action reaches a connector
(SECURITY_AND_GOVERNANCE.md §3 step 8, CLAUDE.md constraint 2).

On ``allow``, or ``needs_approval`` once a person approved that payload, the gateway issues
a signed token bound to the organization, the action request and its payload hash, valid for
a few minutes. The connector worker redeems it: the signature, expiry, decision, approval and
pause state are checked again, and a row in ``action_execution`` makes the token single-use.
Only ``redeem`` builds an ``ApprovedAction`` (a Semgrep rule enforces this).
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
from mos.connectors.sdk import ApprovedAction, ExecutionResult, Verification
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.governance import approvals
from mos.governance.models import ActionExecution, ActionRequest, Approval
from mos.governance.service import covering_pause, suspended

VERSION = "v1"


def _now() -> int:
    return int(datetime.now(UTC).timestamp())


def _signature(key: bytes, org_id: UUID, request: ActionRequest, expires: int) -> str:
    message = f"{VERSION}|{org_id}|{request.id}|{request.payload_hash}|{expires}".encode()
    digest = hmac.new(key, message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def issue(
    key: bytes,
    ctx: OrgContext,
    request: ActionRequest,
    ttl_seconds: int,
    approval: Approval | None = None,
) -> str:
    """A token for an ``allow`` decision, or for ``needs_approval`` with its approved
    approval (``approvals.authorize`` returns both after checking the content)."""
    problem = approvals.refusal(request, approval)
    if problem is not None:
        raise problem
    expires = _now() + ttl_seconds
    return f"{VERSION}.{request.id}.{expires}.{_signature(key, ctx.org_id, request, expires)}"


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
    try:
        version, request_id, expires_text, signature = token.split(".")
        request_uuid, expires = UUID(request_id), int(expires_text)
    except ValueError:
        raise _invalid() from None
    if version != VERSION:
        raise _invalid()
    request = await session.get(ActionRequest, request_uuid)
    # Another organization's request is invisible here (RLS), so it fails like a bad token.
    if request is None:
        raise _invalid()
    expected = _signature(key, ctx.org_id, request, expires)
    if not hmac.compare_digest(expected, signature):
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
    # A suspension or a pause that came after the decision still stops the action.
    if await suspended(session, ctx.org_id):
        raise ProblemError(
            409, "organization_suspended", "the organization is suspended by the platform"
        )
    paused_at = await covering_pause(
        session,
        request.brand_id,
        request.department,
        request.channel,
        request.target_ref.get("campaign_id") and str(request.target_ref["campaign_id"]),
    )
    if paused_at is not None:
        raise ProblemError(409, "paused", f"actions are paused at {paused_at} scope")

    execution_id = await session.scalar(
        insert(ActionExecution)
        .values(
            organization_id=ctx.org_id,
            action_request_id=request.id,
            status="executing",
            started_by_type=ctx.actor_type,
            started_by_ref=str(ctx.actor_id) if ctx.actor_id else None,
        )
        .on_conflict_do_nothing(index_elements=["action_request_id"])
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
        idempotency_key=request.idempotency_key,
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
        },
    )
    return execution
