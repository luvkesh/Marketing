"""Optional two-step sign-in for the signed-in person (mos.iam.two_step).

GET shows whether it is on; POST /setup gives a QR code and a ticket; POST with the ticket
and the first code turns it on; DELETE turns it off after a fresh sign-in with the code.
Each change goes into the activity history of every organization the person belongs to.
"""

import base64
import time
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel, Field

from mos.api.deps import CurrentPrincipal, Maker, RecentSignIn
from mos.api.http_security import enforce_request_limit
from mos.core.config import Settings
from mos.core.errors import ProblemError
from mos.iam import totp, two_step
from mos.paylinks import qr

router = APIRouter(prefix="/api/v1/me/two-step", tags=["identity"])

# Codes are six digits: a few tries a minute per person keeps guessing hopeless.
CODE_TRIES_PER_MINUTE = 5


class TwoStepOut(BaseModel):
    available: bool
    on: bool
    since: datetime | None
    required_for_everyone: bool
    needed_for_sensitive: bool


class TwoStepSetupOut(BaseModel):
    ticket: str
    # For typing into the app by hand, in groups of four.
    secret: str
    otpauth_uri: str
    qr_svg_data_uri: str
    expires_in_seconds: int


class TwoStepConfirm(BaseModel):
    ticket: Annotated[str, Field(min_length=10, max_length=1000)]
    code: Annotated[str, Field(min_length=6, max_length=10)]


def _factors(request: Request) -> two_step.SecondFactors:
    factors: two_step.SecondFactors | None = request.app.state.second_factors
    if factors is None:
        raise ProblemError(404, "two_step_not_offered", "two-step sign-in is not offered here")
    return factors


def _out(settings: Settings, found: list[two_step.Factor] | None) -> TwoStepOut:
    s = two_step.status(settings, found)
    return TwoStepOut(
        available=s.available,
        on=s.on,
        since=datetime.fromtimestamp(s.since, UTC) if s.since is not None else None,
        required_for_everyone=s.required_for_everyone,
        needed_for_sensitive=s.needed_for_sensitive,
    )


@router.get("", response_model=TwoStepOut)
async def get_two_step(request: Request, principal: CurrentPrincipal) -> TwoStepOut:
    settings: Settings = request.app.state.settings
    factors: two_step.SecondFactors | None = request.app.state.second_factors
    found = await factors.factors(principal.subject) if factors is not None else None
    return _out(settings, found)


@router.post("/setup", response_model=TwoStepSetupOut)
async def start_setup(request: Request, principal: CurrentPrincipal) -> TwoStepSetupOut:
    factors = _factors(request)
    settings: Settings = request.app.state.settings
    if await factors.factors(principal.subject):
        raise ProblemError(409, "two_step_already_on", "two-step sign-in is already on")
    secret = totp.new_secret()
    uri = totp.otpauth_uri(secret, settings.two_step_issuer, principal.email)
    svg = qr.image(uri, "svg")
    return TwoStepSetupOut(
        ticket=two_step.issue_ticket(
            settings.execution_token_key,
            user_id=str(principal.user_id),
            secret=secret,
            now=time.time(),
        ),
        secret=" ".join(secret[i : i + 4] for i in range(0, len(secret), 4)),
        otpauth_uri=uri,
        qr_svg_data_uri="data:image/svg+xml;base64," + base64.b64encode(svg).decode(),
        expires_in_seconds=two_step.TICKET_SECONDS,
    )


@router.post("", response_model=TwoStepOut, status_code=status.HTTP_201_CREATED)
async def turn_on(
    body: TwoStepConfirm, request: Request, principal: CurrentPrincipal, maker: Maker
) -> TwoStepOut:
    factors = _factors(request)
    settings: Settings = request.app.state.settings
    await enforce_request_limit(
        request.app.state.rate_limiter,
        f"two-step:{principal.user_id}",
        per_minute=CODE_TRIES_PER_MINUTE,
        burst=CODE_TRIES_PER_MINUTE,
    )
    secret = two_step.open_ticket(
        settings.execution_token_key, body.ticket, user_id=str(principal.user_id), now=time.time()
    )
    if not totp.verify(secret, body.code, time.time()):
        raise two_step.invalid_code()
    if await factors.factors(principal.subject):
        raise ProblemError(409, "two_step_already_on", "two-step sign-in is already on")
    await factors.add(
        principal.subject,
        secret=secret,
        issuer=settings.two_step_issuer,
        account=principal.email,
        code=body.code.strip().replace(" ", ""),
    )
    await two_step.record_change(maker, principal.user_id, "user.two_step_on", {"method": "app"})
    return _out(settings, await factors.factors(principal.subject))


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def turn_off(
    request: Request, principal: CurrentPrincipal, maker: Maker, sign_in: RecentSignIn
) -> Response:
    factors = _factors(request)
    settings: Settings = request.app.state.settings
    if settings.step_up_provider_requires_mfa:
        # The provider would only ask the person to set it up again at their next sign-in.
        raise ProblemError(
            409,
            "two_step_required_for_everyone",
            "two-step sign-in is required for everyone here, so it can't be turned off",
        )
    if not await factors.factors(principal.subject):
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    # Only someone who just gave the code may take it away.
    sign_in.require("account.two_step_off")
    removed = await factors.remove_all(principal.subject)
    await two_step.record_change(
        maker, principal.user_id, "user.two_step_off", {"factors_removed": removed}
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
