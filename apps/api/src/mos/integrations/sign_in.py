"""Connecting a platform with a person's sign-in (backlog 2.5.3).

1. ``start``: the person who will connect is sent to the provider with a single-use state
   and a PKCE challenge. Only the state's hash is kept.
2. ``complete``: the provider sends them back with a code. It is exchanged for tokens, the
   scopes are checked (Google lets people untick some), the accounts the sign-in reaches
   are listed, and the tokens are sealed in the vault. The API never reads them again.
3. ``connect_from``: the person connects one or more of the listed accounts. Each is an
   ``integration.connect`` decision of the Action Gateway, as for every connection.

A sign-in is personal: only the person who started it can complete it or connect from it.
One that no account was connected from is deleted from the vault once it expires.
"""

import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import cast
from uuid import UUID

import httpx
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors import oauth
from mos.connectors.sdk import ConnectorError, SignInConnector, deployment_ready
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.storage import ObjectStore
from mos.integrations import service
from mos.integrations.models import IntegrationAccount, IntegrationSignIn
from mos.vault import service as vault
from mos.vault.keys import Sealer

START_TTL = timedelta(minutes=10)
CHOOSE_TTL = timedelta(minutes=30)
MAX_ACCOUNTS = 200


@dataclass(frozen=True)
class SignInDeps:
    http: httpx.AsyncClient
    sealer: Sealer
    # The OAuth clients configured for this deployment, by provider key.
    apps: dict[str, oauth.OAuthApp]
    # Keys ``subject_hash`` (Settings.sign_in_subject_key); None records no subject.
    subject_key: SecretStr | None = None


def subject_hash(key: SecretStr | None, provider: str, subject: str | None) -> str | None:
    """Whose grant a sign-in is, without storing the provider's user id: HMAC-SHA256 of the
    provider and id under the deployment's key. Two sign-ins of the same person to the same
    provider get the same hash."""
    if key is None or not subject:
        return None
    message = f"{provider}\n{subject}".encode()
    return hmac.new(key.get_secret_value().encode(), message, hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class Completed:
    """A refusal is returned, not raised, so the failed sign-in is committed first."""

    sign_in: IntegrationSignIn
    problem: ProblemError | None = None


def _connector(platform: str) -> SignInConnector:
    connector = service.connector_for(platform)
    if connector.profile.oauth_provider is None or not hasattr(connector, "accounts"):
        raise ProblemError(422, "no_sign_in", f"{platform} does not connect with a sign-in")
    return cast(SignInConnector, connector)


def _provider(key: str) -> oauth.OAuthProvider:
    provider = oauth.PROVIDERS.get(key)
    if provider is None:
        raise ProblemError(422, "no_sign_in", f"no sign-in provider {key!r}")
    return provider


async def start(
    session: AsyncSession,
    ctx: OrgContext,
    deps: SignInDeps,
    brand_id: UUID,
    platform: str,
    now: datetime,
) -> tuple[IntegrationSignIn, str]:
    """Begin a sign-in; returns it and the provider URL to send the person to."""
    if ctx.user_id is None:
        raise ProblemError(403, "people_only", "only a person can sign in to a platform")
    connector = _connector(platform)
    profile = connector.profile
    assert profile.oauth_provider is not None  # noqa: S101 (checked by _connector)
    if not deployment_ready(connector):
        raise ProblemError(
            422,
            "sign_in_not_configured",
            "this platform is not set up for this deployment yet",
        )
    provider = _provider(profile.oauth_provider)
    app = deps.apps.get(provider.key)
    if app is None:
        raise ProblemError(
            422,
            "sign_in_not_configured",
            f"{provider.name} sign-in is not set up for this deployment yet",
        )
    await expire_abandoned(session, ctx, brand_id, now)
    state, verifier = oauth.new_state(), oauth.new_code_verifier()
    row = IntegrationSignIn(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        platform=platform,
        provider=provider.key,
        started_by=ctx.user_id,
        status="started",
        state_hash=oauth.state_hash(state),
        code_verifier=verifier,
        scopes=list(profile.oauth_scopes),
        expires_at=now + START_TTL,
        accounts=[],
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "integration.sign_in_started",
        "integration_sign_in",
        row.id,
        {"platform": platform, "provider": provider.key},
    )
    url = oauth.authorization_url(
        provider,
        app,
        (*profile.oauth_scopes, *profile.oauth_optional_scopes),
        state=state,
        code_verifier=verifier,
    )
    return row, url


async def get_sign_in(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, sign_in_id: UUID
) -> IntegrationSignIn:
    """Only the person who started a sign-in sees it."""
    row = await session.get(IntegrationSignIn, sign_in_id, with_for_update=True)
    if row is None or row.brand_id != brand_id or row.started_by != ctx.user_id:
        raise not_found("sign-in")
    return row


async def _fail(
    session: AsyncSession, ctx: OrgContext, row: IntegrationSignIn, reason: str
) -> None:
    row.status = "failed"
    row.code_verifier = None
    row.error = reason[:300]
    await session.flush()
    await audit.record(
        session,
        ctx,
        "integration.sign_in_failed",
        "integration_sign_in",
        row.id,
        {"platform": row.platform, "reason": reason[:300]},
    )


async def complete(
    session: AsyncSession,
    ctx: OrgContext,
    deps: SignInDeps,
    row: IntegrationSignIn,
    *,
    state: str,
    code: str | None,
    error: str | None,
    now: datetime,
) -> Completed:
    if row.status != "started":
        raise ProblemError(409, "sign_in_used", "this sign-in has already been completed")
    if not hmac.compare_digest(oauth.state_hash(state), row.state_hash):
        # A wrong state may be a forged callback: the sign-in cannot be completed after it.
        await _fail(session, ctx, row, "state_mismatch")
        return Completed(row, ProblemError(400, "state_mismatch", "this sign-in link is not valid"))
    if now >= row.expires_at:
        await _expire(session, ctx, row)
        return Completed(
            row, ProblemError(410, "sign_in_expired", "the sign-in took too long; start again")
        )
    if error is not None or not code:
        reason = (error or "no_code")[:60]
        await _fail(session, ctx, row, reason)
        if reason == "access_denied":
            problem = ProblemError(409, "sign_in_declined", "access was not granted")
        else:
            problem = ProblemError(422, "sign_in_failed", f"the provider reported {reason!r}")
        return Completed(row, problem)

    connector = _connector(row.platform)
    provider = _provider(row.provider)
    app = deps.apps.get(provider.key)
    verifier = row.code_verifier
    if app is None or verifier is None:
        await _fail(session, ctx, row, "not_configured")
        return Completed(
            row, ProblemError(422, "sign_in_not_configured", f"{provider.name} sign-in is off")
        )
    try:
        grant = await oauth.exchange_code(
            deps.http,
            provider,
            app,
            code=code,
            code_verifier=verifier,
            requested=tuple(row.scopes),
            now=now,
        )
        missing = sorted(set(row.scopes) - set(grant.scopes))
        if missing:
            await _fail(session, ctx, row, "scope_missing")
            return Completed(
                row,
                ProblemError(
                    422,
                    "scope_missing",
                    "some permissions were not granted; sign in again and allow all of them",
                    {"missing": missing},
                ),
            )
        choices = await connector.accounts(grant.access_token, oauth.token_prover(provider, app))
    except ConnectorError as exc:
        await _fail(session, ctx, row, f"{type(exc).__name__}: {exc}")
        status, code_name = (
            (503, "platform_unavailable") if exc.retryable else (422, "sign_in_failed")
        )
        return Completed(row, ProblemError(status, code_name, str(exc)[:300]))
    if not choices:
        await _fail(session, ctx, row, "no_accounts")
        return Completed(
            row,
            ProblemError(
                422, "no_accounts", f"this sign-in reaches no {row.platform} accounts to connect"
            ),
        )

    credential = await vault.store(
        session,
        ctx,
        deps.sealer,
        vault.OAuthTokens(grant.access_token, grant.refresh_token, grant.expires_at, grant.scopes),
        brand_id=row.brand_id,
        provider=provider.key,
        subject_hash=subject_hash(deps.subject_key, provider.key, grant.subject),
    )
    row.status = "signed_in"
    row.code_verifier = None
    row.credential_id = credential.id
    row.accounts = [
        {"account_ref": c.account_ref, "display_name": c.display_name, "detail": c.detail}
        for c in choices[:MAX_ACCOUNTS]
    ]
    row.signed_in_at = now
    row.expires_at = now + CHOOSE_TTL
    await session.flush()
    await audit.record(
        session,
        ctx,
        "integration.signed_in",
        "integration_sign_in",
        row.id,
        {
            "platform": row.platform,
            "scopes": list(grant.scopes),
            "accounts": len(row.accounts),
            "credential_id": str(credential.id),
        },
    )
    return Completed(row)


async def connect_from(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: service.TokenConfig,
    row: IntegrationSignIn,
    *,
    account_ref: str,
    idempotency_key: str | None,
    now: datetime,
) -> service.Outcome:
    if row.status == "signed_in" and now >= row.expires_at:
        await _expire(session, ctx, row)
    if row.status == "signed_in" and row.credential_id is None:
        # Its tokens went with the last account it connected (a sign-in from before that
        # ended it): it cannot connect anything more.
        row.status = "expired"
        row.error = service.SIGN_IN_ENDED
        await session.flush()
    if row.status == "expired":
        return service.Outcome(
            None,
            problem=ProblemError(
                409, "sign_in_expired", "this sign-in can no longer connect accounts; sign in again"
            ),
        )
    if row.status != "signed_in":
        return service.Outcome(
            None,
            problem=ProblemError(
                409, "sign_in_not_ready", f"this sign-in is {row.status}; start a new one"
            ),
        )
    choice = next((a for a in row.accounts if a["account_ref"] == account_ref), None)
    if choice is None:
        raise ProblemError(422, "unknown_account", "this sign-in did not list that account")
    # Set together with status signed_in (and cleared above when the tokens are gone).
    assert row.credential_id is not None  # noqa: S101
    assert row.signed_in_at is not None  # noqa: S101
    return await service.connect(
        session,
        ctx,
        store,
        tokens,
        row.brand_id,
        platform=row.platform,
        account_ref=account_ref,
        display_name=choice["display_name"],
        idempotency_key=idempotency_key,
        sign_in=service.SignedIn(
            row.id, row.credential_id, _provider(row.provider).name, row.signed_in_at
        ),
    )


async def _expire(session: AsyncSession, ctx: OrgContext, row: IntegrationSignIn) -> None:
    """End a sign-in. Its sealed tokens are deleted unless an account was connected with
    them."""
    row.status = "expired"
    row.code_verifier = None
    credential_id = row.credential_id
    if credential_id is not None:
        used = await session.scalar(
            select(IntegrationAccount.id)
            .where(IntegrationAccount.credential_id == credential_id)
            .limit(1)
        )
        if used is None:
            row.credential_id = None
            await session.flush()
            await vault.destroy(session, ctx, credential_id, reason="sign-in expired unused")
    await session.flush()


async def expire_abandoned(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, now: datetime
) -> int:
    """Expire the brand's sign-ins past their time (run whenever a new one starts)."""
    rows = list(
        await session.scalars(
            select(IntegrationSignIn)
            .where(
                IntegrationSignIn.brand_id == brand_id,
                IntegrationSignIn.status.in_(("started", "signed_in")),
                IntegrationSignIn.expires_at <= now,
            )
            .order_by(IntegrationSignIn.created_at)
            .with_for_update()
        )
    )
    for row in rows:
        await _expire(session, ctx, row)
    return len(rows)


async def connected_refs(session: AsyncSession, brand_id: UUID, platform: str) -> dict[str, UUID]:
    """The brand's connected accounts on the platform, by account ref."""
    rows = await session.execute(
        select(IntegrationAccount.account_ref, IntegrationAccount.id).where(
            IntegrationAccount.brand_id == brand_id,
            IntegrationAccount.platform == platform,
            IntegrationAccount.status == "connected",
        )
    )
    return {ref: account_id for ref, account_id in rows}
