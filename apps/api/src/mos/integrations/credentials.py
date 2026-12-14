"""Access tokens for one platform call, in the connector worker only.

The worker opens an account's sealed sign-in (mos.vault), refreshes the access token with
the provider when it is about to expire (sealing the new one in its place), and hands the
access token to the connector inside ``Account`` for that call. Nothing else in the
product can open a sign-in: the API process seals and never opens (Semgrep rule
``mos-vault-open-only-in-worker`` limits opening to this module and the worker step).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

import httpx
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors import oauth
from mos.connectors.sdk import AuthExpiredError, TokenProver, TransientError
from mos.core.config import Settings
from mos.core.db import OrgContext
from mos.integrations.models import IntegrationAccount
from mos.vault import service as vault
from mos.vault.keys import Opener, Sealer, VaultError, build_opener, build_sealer

# Refresh this long before the provider says the token ends, so a call never starts with
# a token that expires mid-way.
REFRESH_MARGIN = timedelta(minutes=5)


@dataclass(frozen=True)
class CredentialAccess:
    opener: Opener
    sealer: Sealer
    http: httpx.AsyncClient
    apps: dict[str, oauth.OAuthApp]


def worker_access(settings: Settings) -> CredentialAccess:
    """Built once by the connector worker (the connectors pool)."""
    return CredentialAccess(
        build_opener(settings),
        build_sealer(settings),
        httpx.AsyncClient(timeout=settings.oauth_timeout_seconds, follow_redirects=False),
        oauth.configured_apps(settings),
    )


def call_prover(access: CredentialAccess, provider_key: str) -> TokenProver | None:
    """Signs the connector's calls when the provider wants each one signed (Meta)."""
    provider = oauth.PROVIDERS.get(provider_key)
    app = access.apps.get(provider_key)
    if provider is None or app is None:
        return None
    return oauth.token_prover(provider, app)


async def access_token(
    session: AsyncSession,
    ctx: OrgContext,
    access: CredentialAccess,
    row: IntegrationAccount,
    provider_key: str,
    now: datetime,
) -> SecretStr:
    """The account's current access token, refreshed first if needed. Raises
    ``AuthExpiredError`` when a person must sign in again, ``TransientError`` when the key
    service or the provider is unavailable."""
    if row.credential_id is None:
        raise AuthExpiredError("this account has no sign-in; connect it again")
    try:
        tokens = await vault.reveal(session, ctx, access.opener, row.credential_id)
    except VaultError as exc:
        if exc.kind == "unavailable":
            raise TransientError(str(exc)) from None
        raise AuthExpiredError("the stored sign-in cannot be used; connect it again") from None
    if tokens.expires_at is None or tokens.expires_at - now > REFRESH_MARGIN:
        return tokens.access_token
    if tokens.refresh_token is None:
        raise AuthExpiredError("the sign-in has expired; connect it again")
    provider = oauth.PROVIDERS.get(provider_key)
    app = access.apps.get(provider_key)
    if provider is None or app is None:
        raise AuthExpiredError(f"{provider_key} sign-in is not set up; it cannot be refreshed")
    # invalid_grant (revoked, or unused for months) raises AuthExpiredError.
    grant = await oauth.refresh(
        access.http,
        provider,
        app,
        refresh_token=tokens.refresh_token,
        scopes=tokens.scopes,
        now=now,
    )
    await vault.replace(
        session,
        ctx,
        access.sealer,
        row.credential_id,
        vault.OAuthTokens(grant.access_token, grant.refresh_token, grant.expires_at, grant.scopes),
    )
    return grant.access_token


# What became of a released sign-in's grant at the provider.
ReleaseOutcome = Literal[
    "revoked",  # the provider withdrew the grant
    "refused",  # the provider did not accept the token (it may already be invalid)
    "shared",  # another sign-in of the same person uses the grant: left in place
    "unknown_person",  # not known whose grant it is: left in place
    "not_supported",  # the provider cannot revoke, or its client is not configured here
    "unreadable",  # the stored sign-in cannot be opened
    "unreachable",  # the provider stayed unavailable; given up
    "in_use",  # an account uses the sign-in again: kept
    "gone",  # already deleted
]


async def release(
    session: AsyncSession,
    ctx: OrgContext,
    access: CredentialAccess,
    credential_id: UUID,
    *,
    action_request_id: UUID | None = None,
    give_up: bool = False,
) -> ReleaseOutcome:
    """Revoke a released sign-in's grant at the provider, then delete the sign-in. The
    grant is revoked only when no other stored sign-in, in any organization, is a grant of
    the same person: Google and Meta withdraw everything the person granted the app, so
    revoking a shared grant would cut off the others. Raises ``TransientError`` while the
    provider or the key service is unavailable; ``give_up`` deletes the sign-in without
    trying again."""
    status = await vault.status(session, credential_id)
    if status is None:
        return "gone"
    in_use = await session.scalar(
        select(IntegrationAccount.id)
        .where(IntegrationAccount.credential_id == credential_id)
        .limit(1)
    )
    if in_use is not None:
        return "in_use"
    outcome: ReleaseOutcome = (
        "unreachable" if give_up else await _revoke_grant(session, ctx, access, status)
    )
    await vault.destroy(session, ctx, credential_id, reason=f"integration revoked; grant {outcome}")
    await audit.record(
        session,
        ctx,
        "integration.sign_in_released",
        "integration_credential",
        credential_id,
        {
            "provider": status.provider,
            "outcome": outcome,
            **({"action_request_id": str(action_request_id)} if action_request_id else {}),
        },
    )
    return outcome


async def _revoke_grant(
    session: AsyncSession, ctx: OrgContext, access: CredentialAccess, status: vault.CredentialStatus
) -> ReleaseOutcome:
    holders = await vault.other_holders(session, status.id)
    if holders is None:
        return "unknown_person"
    if holders > 0:
        return "shared"
    provider = oauth.PROVIDERS.get(status.provider)
    app = access.apps.get(status.provider)
    if provider is None or provider.revoke_url is None or app is None:
        return "not_supported"
    try:
        tokens = await vault.reveal(session, ctx, access.opener, status.id)
    except VaultError as exc:
        if exc.kind == "unavailable":
            raise TransientError(str(exc)) from None
        return "unreadable"
    # Google: revoking the refresh token withdraws the grant; Meta has only an access token.
    token = tokens.refresh_token or tokens.access_token
    return "revoked" if await oauth.revoke(access.http, provider, app, token) else "refused"
