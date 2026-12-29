"""The address Meta's app sends its webhooks to: Instagram and Facebook comments and private
messages of every connected account (``mos.integrations.meta_webhooks``).

It is entered once in Meta's App Dashboard as the callback URL, with our verify token. It
is not signed in: a POST is read only when Meta's signature over the body matches the
app secret.
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.deps import Maker
from mos.community import messages
from mos.core.config import Settings
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.integrations import meta_webhooks

router = APIRouter(prefix="/api/v1/hooks", tags=["meta webhooks"])


class MetaHookOut(BaseModel):
    notices: int = Field(description="Changes in the body that we use.")
    new: int = Field(description="Of those, the ones not seen before, per account.")
    unknown_accounts: int = Field(description="Changes for an account nobody connected.")


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


@router.get("/meta", response_class=PlainTextResponse)
async def meta_webhook_check(
    request: Request,
    mode: Annotated[str, Query(alias="hub.mode", max_length=40)] = "",
    token: Annotated[str, Query(alias="hub.verify_token", max_length=200)] = "",
    challenge: Annotated[str, Query(alias="hub.challenge", max_length=200)] = "",
) -> str:
    """Meta's set-up check: answers its challenge when the verify token is ours. 403
    ``bad_verify_token`` otherwise."""
    secret = _settings(request).meta_webhook_verify_token
    answer = meta_webhooks.challenge(
        {"hub.mode": mode, "hub.verify_token": token, "hub.challenge": challenge},
        secret.get_secret_value() if secret is not None else None,
    )
    if answer is None:
        raise ProblemError(403, "bad_verify_token", "the verify token does not match")
    return answer


async def _unsent(
    session: AsyncSession,
    ctx: OrgContext,
    target: meta_webhooks.Target,
    notice: meta_webhooks.Notice,
) -> None:
    """A message the customer unsent is deleted from our copy at once."""
    if notice.kind == "message_deleted":
        await messages.forget_unsent(session, ctx, target.account_id, [notice.ref])


@router.post("/meta", response_model=MetaHookOut)
async def meta_webhook(request: Request, maker: Maker) -> MetaHookOut:
    """Where Meta sends changes to connected Pages and Instagram accounts. The signature
    (``X-Hub-Signature-256``, over the body as sent) is checked with the app secret before
    anything is read: 401 without a good one. A change sent again changes nothing; one for
    an account nobody connected is answered and dropped, so Meta does not retry it."""
    body = await request.body()
    if len(body) > meta_webhooks.MAX_BODY:
        raise ProblemError(413, "too_large", "the notice is too large")
    secret = _settings(request).meta_app_secret
    header = request.headers.get(meta_webhooks.SIGNATURE_HEADER, "")
    if not meta_webhooks.signed(
        body, header, secret.get_secret_value() if secret is not None else None
    ):
        raise ProblemError(401, "bad_signature", "the signature does not match")
    notices = meta_webhooks.parse(body, datetime.now(UTC))
    done = await meta_webhooks.receive(maker, notices, _unsent)
    return MetaHookOut(notices=done.notices, new=done.new, unknown_accounts=done.unknown_accounts)
