"""Connecting a platform with a token the person pastes (Mastodon, Discord, and later
Telegram, Bluesky and others that need no OAuth app of ours).

The person pastes what the platform's own settings show them (an access token, a webhook
link) with any plain fields the platform needs (a server address). In one request:

1. The fields are checked against the connector's ``TokenSignIn`` (required, pattern).
2. The connector checks them with the platform and says which one account they reach
   (``TokenConnector.token_account``). A refused token is an error; nothing is stored.
3. The secret is sealed in the vault (kind ``api_token``, provider = the platform), and a
   completed ``integration_sign_in`` is kept, so the account has the same history as one
   connected with an OAuth sign-in.
4. The account is connected as an ``integration.connect`` decision of the Action Gateway,
   as for every connection.

The API process seals and never opens: from here on only the connector worker opens the
secret, for one call at a time.
"""

import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.oauth import state_hash
from mos.connectors.sdk import ConnectorError, TokenConnector, TokenSignIn
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.integrations import service
from mos.integrations.models import IntegrationSignIn
from mos.vault import service as vault
from mos.vault.keys import Sealer

MAX_FIELD = 2000


@dataclass(frozen=True)
class Connected:
    outcome: service.Outcome
    sign_in: IntegrationSignIn | None = None


def _connector(platform: str) -> tuple[TokenConnector, TokenSignIn]:
    connector = service.connector_for(platform)
    spec = connector.profile.token_sign_in
    if spec is None or not hasattr(connector, "token_account"):
        raise ProblemError(422, "no_token_sign_in", f"{platform} does not connect with a token")
    return cast(TokenConnector, connector), spec


def checked_fields(spec: TokenSignIn, fields: Mapping[str, str]) -> dict[str, str]:
    """The fields the platform takes, trimmed, each present and matching its pattern. The
    problem names fields by key only, never their values."""
    known = {f.key for f in spec.fields}
    unknown = sorted(set(fields) - known)
    if unknown:
        raise ProblemError(422, "unknown_fields", "these fields are not asked for", unknown)
    out: dict[str, str] = {}
    bad: list[str] = []
    for field in spec.fields:
        value = (fields.get(field.key) or "").strip()
        if (
            not value
            or len(value) > MAX_FIELD
            or (field.pattern is not None and re.fullmatch(field.pattern, value) is None)
        ):
            bad.append(field.key)
            continue
        out[field.key] = value
    if bad:
        raise ProblemError(422, "fields_invalid", "fill these in as the platform shows them", bad)
    return out


async def connect(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: service.TokenConfig,
    sealer: Sealer,
    brand_id: UUID,
    *,
    platform: str,
    fields: Mapping[str, str],
    idempotency_key: str | None,
    now: datetime,
) -> Connected:
    """Check the pasted token with the platform, seal it and connect the account it
    reaches. A refusal is returned in ``outcome.problem`` once what was decided is kept."""
    if ctx.user_id is None:
        raise ProblemError(403, "people_only", "only a person can connect a platform")
    connector, spec = _connector(platform)
    values = checked_fields(spec, fields)
    try:
        grant = await connector.token_account(values)
    except ConnectorError as exc:
        status, code = (503, "platform_unavailable") if exc.retryable else (422, "token_refused")
        return Connected(service.Outcome(None, problem=ProblemError(status, code, str(exc)[:300])))

    credential = await vault.store(
        session,
        ctx,
        sealer,
        vault.OAuthTokens(grant.secret),
        brand_id=brand_id,
        provider=platform,
        kind="api_token",
    )
    choice = grant.account
    row = IntegrationSignIn(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        platform=platform,
        provider=platform,
        started_by=ctx.user_id,
        status="signed_in",
        # No redirect comes back to a pasted token; a random state keeps the column's rule.
        state_hash=state_hash(secrets.token_urlsafe(32)),
        code_verifier=None,
        scopes=[],
        expires_at=now,
        signed_in_at=now,
        credential_id=credential.id,
        accounts=[
            {
                "account_ref": choice.account_ref,
                "display_name": choice.display_name,
                "detail": choice.detail,
            }
        ],
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "integration.token_pasted",
        "integration_sign_in",
        row.id,
        {"platform": platform, "credential_id": str(credential.id), "accounts": 1},
    )
    outcome = await service.connect(
        session,
        ctx,
        store,
        tokens,
        brand_id,
        platform=platform,
        account_ref=choice.account_ref,
        display_name=choice.display_name,
        idempotency_key=idempotency_key,
        sign_in=service.SignedIn(row.id, credential.id, platform, now),
    )
    if outcome.problem is not None or outcome.account is None:
        row.status = "expired"
        row.credential_id = None
        await session.flush()
        await vault.destroy(session, ctx, credential.id, reason="token not connected")
    return Connected(outcome, row)
