from collections.abc import Callable, Coroutine
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Path, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.api.http_security import enforce_request_limit, subject_key
from mos.core.config import Settings
from mos.core.db import OrgContext, set_tenant, user_session
from mos.core.errors import ProblemError, forbidden, not_found
from mos.core.observability import tag_organization
from mos.core.storage import ObjectStore
from mos.iam import service as iam
from mos.iam import sessions, step_up
from mos.iam.auth import TokenVerifier, Verifier
from mos.model_gateway.media import MediaGateway
from mos.tenancy.models import Brand, Organization

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    user_id: UUID
    email: str
    # The sign-in provider's id for the person (the token's ``sub``).
    subject: str = ""
    authentication: step_up.Authentication = step_up.UNKNOWN
    # The WorkOS session of an own-screens session token (mos.iam.sessions); None for the
    # hosted sign-in's tokens.
    session_id: str | None = None


def get_store(request: Request) -> ObjectStore:
    store: ObjectStore = request.app.state.store
    return store


Store = Annotated[ObjectStore, Depends(get_store)]


def get_maker(request: Request) -> async_sessionmaker[AsyncSession]:
    maker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    return maker


Maker = Annotated[async_sessionmaker[AsyncSession], Depends(get_maker)]


def get_media(request: Request) -> MediaGateway | None:
    """The image generation gateway, or None while no provider is chosen (OD-16)."""
    media: MediaGateway | None = request.app.state.media
    return media


Media = Annotated[MediaGateway | None, Depends(get_media)]


async def get_principal(
    request: Request,
    maker: Maker,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Principal:
    verifier: Verifier | None = request.app.state.verifier
    if creds is None or verifier is None:
        raise ProblemError(401, "unauthenticated", "bearer token required")
    claims = verifier.verify(creds.credentials)
    if claims.session_id is not None:
        # An own-screens session token: its sign-in is dated by its session (mos.iam.sessions).
        at = await sessions.signed_in_at(request.app.state.signin_redis, claims.session_id)
        claims = replace(claims, authentication=replace(claims.authentication, auth_time=at))
    settings: Settings = request.app.state.settings
    if settings.second_step == "own":
        await _require_second_step(request, claims.session_id)
    if claims.client_id is not None and claims.client_id in settings.admin_client_ids:
        # The operator's admin sign-in is no use on the product API.
        raise ProblemError(401, "unauthenticated", "admin sign-in tokens are for /admin only")
    await enforce_request_limit(
        request.app.state.rate_limiter,
        subject_key(claims.issuer, claims.subject),
        per_minute=settings.api_rate_limit_per_minute,
        burst=settings.api_rate_limit_burst,
    )
    async with maker() as session, session.begin():
        user = await iam.upsert_user(session, claims)
    return Principal(
        user_id=user.id,
        email=user.email,
        subject=claims.subject,
        session_id=claims.session_id,
        authentication=claims.authentication,
    )


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]

# Where a first-step sign-in may go before its second step (mos.iam.second_step routes).
SECOND_STEP_PREFIX = "/api/v1/sign-in/second-step"


async def _require_second_step(request: Request, session_id: str | None) -> None:
    """With the app's own second step (MOS_SECOND_STEP=own), a sign-in counts only once its
    code is right: until then its session reaches the second-step routes only. The hosted
    sign-in page has no such step, so its tokens are refused outright."""
    if session_id is None:
        raise ProblemError(401, "unauthenticated", "sign in again on the sign-in screens")
    path = request.url.path
    if path == SECOND_STEP_PREFIX or path.startswith(SECOND_STEP_PREFIX + "/"):
        return
    if not await sessions.second_step_done(request.app.state.signin_redis, session_id):
        raise ProblemError(401, "second_step_required", "finish the second sign-in step first")


async def mark_second_step_done(request: Request, principal: Principal) -> None:
    """app.state.second_step_done: the person typed the right code, so their session may go on."""
    if principal.session_id is not None:
        await sessions.mark_second_step(request.app.state.signin_redis, principal.session_id)


@dataclass(frozen=True)
class StepUp:
    """For routes that change something sensitive: ``require`` raises the RFC 9470 challenge
    unless the caller signed in with a second factor within the configured minutes."""

    authentication: step_up.Authentication
    policy: step_up.StepUpPolicy

    def require(self, action: str) -> None:
        step_up.require(self.authentication, self.policy, datetime.now(UTC), action)


def session_signed_in_with_two_steps(settings: Settings, principal: Principal) -> bool:
    """An own-screens session (its token names a session) whose sign-in had a second step
    for sure, though WorkOS session tokens carry no ``amr``/``acr``: either this app asked
    for it (MOS_SECOND_STEP=own; ``get_principal`` refuses the session until it is passed)
    or the WorkOS environment requires two-step sign-in for everyone."""
    if principal.session_id is None:
        return False
    return settings.second_step == "own" or settings.auth_session_requires_mfa


def get_step_up(request: Request, principal: CurrentPrincipal) -> StepUp:
    settings: Settings = request.app.state.settings
    policy = step_up.StepUpPolicy(
        max_age_seconds=settings.step_up_max_age_seconds,
        acr_values=settings.step_up_acr_values,
        amr_values=settings.step_up_amr_values,
        provider_requires_mfa=settings.step_up_provider_requires_mfa
        or session_signed_in_with_two_steps(settings, principal),
    )
    return StepUp(principal.authentication, policy)


RecentSignIn = Annotated[StepUp, Depends(get_step_up)]


async def _member_context(session: AsyncSession, org_id: UUID, user_id: UUID) -> OrgContext:
    """The caller's context in an active organization (in a ``user_session``)."""
    ctx = await iam.context_for(session, org_id, user_id)
    status = await session.scalar(select(Organization.status).where(Organization.id == org_id))
    # Suspended by the platform operator: nobody in it can read or change anything.
    if status == "suspended":
        raise ProblemError(
            403, "organization_suspended", "this organization is suspended; contact support"
        )
    if status != "active":
        raise not_found("organization")
    tag_organization(str(ctx.org_id))
    return ctx


async def get_org_context(
    org_id: Annotated[UUID, Path()], principal: CurrentPrincipal, maker: Maker
) -> OrgContext:
    async with user_session(principal.user_id, maker) as session:
        return await _member_context(session, org_id, principal.user_id)


def require(permission: str) -> Callable[..., Coroutine[Any, Any, OrgContext]]:
    async def dependency(ctx: Annotated[OrgContext, Depends(get_org_context)]) -> OrgContext:
        if permission not in ctx.permissions:
            raise forbidden(permission)
        return ctx

    return dependency


def ensure_brand_access(ctx: OrgContext, brand_id: UUID) -> None:
    if ctx.brand_ids is not None and brand_id not in ctx.brand_ids:
        raise not_found("brand")


@dataclass(frozen=True)
class BrandScope:
    ctx: OrgContext
    brand_id: UUID


def brand_scope(permission: str) -> Callable[..., Coroutine[Any, Any, BrandScope]]:
    """Org membership + permission + brand-level access for ``/orgs/{org}/brands/{brand}/...``.

    The brand must exist in the organization (row-level security scopes the read): a
    member with access to every brand would otherwise reach another organization's brand
    id, and unique indexes or foreign keys on it would answer for that organization
    (black-box isolation suite, backlog 9.6.1)."""

    async def dependency(
        org_id: Annotated[UUID, Path()],
        brand_id: Annotated[UUID, Path()],
        principal: CurrentPrincipal,
        maker: Maker,
    ) -> BrandScope:
        # Membership, permission and the brand in one transaction: every brand page makes
        # several of these requests, and each transaction costs database round trips. The
        # checks and their order are those of ``require`` followed by the brand's.
        async with user_session(principal.user_id, maker) as session:
            ctx = await _member_context(session, org_id, principal.user_id)
            if permission not in ctx.permissions:
                raise forbidden(permission)
            ensure_brand_access(ctx, brand_id)
            await set_tenant(session, ctx.org_id, ctx.user_id)
            if await session.scalar(select(Brand.id).where(Brand.id == brand_id)) is None:
                raise not_found("brand")
        return BrandScope(ctx, brand_id)

    return dependency


async def still_allowed(
    maker: async_sessionmaker[AsyncSession], scope: BrandScope, permission: str
) -> bool:
    """For a long-lived answer (a live updates stream): whether the person who opened it
    still holds ``permission`` on that brand of an active organization, read afresh. A
    removed, suspended or narrowed member gets False, and the answer ends."""
    user_id = scope.ctx.user_id
    if user_id is None:
        return False
    try:
        async with user_session(user_id, maker) as session:
            ctx = await _member_context(session, scope.ctx.org_id, user_id)
            if permission not in ctx.permissions:
                return False
            ensure_brand_access(ctx, scope.brand_id)
    except ProblemError:
        return False
    return True


# --- platform admin (backlog 1.7.1) ------------------------------------------------------


@dataclass(frozen=True)
class PlatformAdmin:
    subject: str
    email: str


def get_platform_maker(request: Request) -> async_sessionmaker[AsyncSession]:
    maker: async_sessionmaker[AsyncSession] = request.app.state.platform_sessionmaker
    return maker


PlatformMaker = Annotated[async_sessionmaker[AsyncSession], Depends(get_platform_maker)]


def get_platform_admin(
    request: Request,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> PlatformAdmin:
    """A token for the admin audience (product tokens fail here), from an allow-listed
    subject, signed in with a second factor within ``admin_session_max_age_seconds``."""
    verifier: TokenVerifier | None = request.app.state.admin_verifier
    if creds is None or verifier is None:
        raise ProblemError(401, "unauthenticated", "admin bearer token required")
    claims = verifier.verify(creds.credentials)
    settings: Settings = request.app.state.settings
    if settings.admin_client_ids and claims.client_id not in settings.admin_client_ids:
        # Same audience as the product (WorkOS): only the admin sign-in's own client counts.
        raise ProblemError(401, "unauthenticated", "sign in through the admin sign-in")
    if claims.subject not in settings.platform_admin_subjects:
        # The subject is given back so the operator can add it to the allow list
        # (MOS_PLATFORM_ADMIN_SUBJECTS); it names only the caller's own account.
        raise ProblemError(
            403,
            "not_platform_admin",
            "this account is not a platform admin",
            {"subject": claims.subject},
        )
    policy = step_up.StepUpPolicy(
        max_age_seconds=settings.admin_session_max_age_seconds,
        acr_values=settings.step_up_acr_values,
        amr_values=settings.step_up_amr_values,
        provider_requires_mfa=settings.step_up_provider_requires_mfa,
    )
    step_up.require(claims.authentication, policy, datetime.now(UTC), "platform.admin")
    return PlatformAdmin(subject=claims.subject, email=claims.email)


CurrentAdmin = Annotated[PlatformAdmin, Depends(get_platform_admin)]
