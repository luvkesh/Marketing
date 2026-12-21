"""The second step of signing in by app, text or WhatsApp code (mos.iam.second_step).

``/api/v1/sign-in/second-step``: used by the app's own sign-in screens right after the first
step, with that step's token. GET lists the person's methods; /start sends a code; /verify
checks it and then calls ``app.state.second_step_done`` (set by the sign-in screens' code
to mark the session). Someone with no method yet sets up their first number here too
(/phone, /phone/verify), which passes the step as well.

``/api/v1/me/second-step``: Preferences. Lists methods and lets a signed-in person add,
change or remove a number. Changing them when one is already set up needs a fresh sign-in,
and the last method can't be removed while two-step is required for everyone.
"""

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel, Field

from mos.api.deps import CurrentPrincipal, Principal, RecentSignIn
from mos.core.config import Settings
from mos.core.errors import ProblemError
from mos.iam.code_senders import Channel
from mos.iam.second_step import Method, SecondStep, Started

sign_in_router = APIRouter(prefix="/api/v1/sign-in/second-step", tags=["identity"])
me_router = APIRouter(prefix="/api/v1/me/second-step", tags=["identity"])

SecondStepDone = Callable[[Request, Principal], Awaitable[None]]


class MethodOut(BaseModel):
    method: Method
    sent_to: str | None
    added_at: datetime | None


class MethodsOut(BaseModel):
    methods: list[MethodOut]
    # Channels this deployment can send codes by ("sms", "whatsapp").
    channels: list[Channel]
    required_for_everyone: bool


class StartIn(BaseModel):
    method: Method


class StartedOut(BaseModel):
    challenge_id: UUID
    method: Method
    sent_to: str | None
    expires_in: int


class VerifyIn(BaseModel):
    challenge_id: UUID
    code: str = Field(min_length=4, max_length=12)


class PhoneIn(BaseModel):
    number: str = Field(min_length=6, max_length=24)
    channel: Channel


def _service(request: Request) -> SecondStep:
    service: SecondStep = request.app.state.second_step
    return service


def _required(request: Request) -> bool:
    settings: Settings = request.app.state.settings
    return settings.step_up_provider_requires_mfa or settings.second_step == "own"


def _started(started: Started) -> StartedOut:
    return StartedOut(
        challenge_id=started.challenge_id,
        method=started.method,
        sent_to=started.sent_to,
        expires_in=started.expires_in,
    )


def _wrong_code() -> ProblemError:
    return ProblemError(400, "second_step_code_wrong", "that code is wrong or has expired")


async def _methods(request: Request, principal: Principal) -> MethodsOut:
    service = _service(request)
    found = await service.methods(principal.user_id, principal.subject)
    return MethodsOut(
        methods=[MethodOut(method=m.method, sent_to=m.sent_to, added_at=m.added_at) for m in found],
        channels=service.channels,
        required_for_everyone=_required(request),
    )


async def _passed(request: Request, principal: Principal) -> None:
    done: SecondStepDone | None = request.app.state.second_step_done
    if done is not None:
        await done(request, principal)


# --- at sign-in ------------------------------------------------------------------------


@sign_in_router.get("", response_model=MethodsOut)
async def sign_in_methods(request: Request, principal: CurrentPrincipal) -> MethodsOut:
    return await _methods(request, principal)


@sign_in_router.post("/start", response_model=StartedOut)
async def sign_in_start(body: StartIn, request: Request, principal: CurrentPrincipal) -> StartedOut:
    started = await _service(request).start(principal.user_id, principal.subject, body.method)
    return _started(started)


@sign_in_router.post("/verify", status_code=status.HTTP_204_NO_CONTENT)
async def sign_in_verify(body: VerifyIn, request: Request, principal: CurrentPrincipal) -> Response:
    ok = await _service(request).verify(principal.user_id, body.challenge_id, body.code, "sign_in")
    if not ok:
        raise _wrong_code()
    await _passed(request, principal)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@sign_in_router.post("/phone", response_model=StartedOut)
async def sign_in_first_phone(
    body: PhoneIn, request: Request, principal: CurrentPrincipal
) -> StartedOut:
    """First number for someone who has no method yet (anyone else signs in with theirs)."""
    service = _service(request)
    if await service.methods(principal.user_id, principal.subject):
        raise ProblemError(
            409, "second_step_already_set_up", "sign in with your code, then change it"
        )
    return _started(await service.start_enrol(principal.user_id, body.channel, body.number))


@sign_in_router.post("/phone/verify", status_code=status.HTTP_204_NO_CONTENT)
async def sign_in_first_phone_verify(
    body: VerifyIn, request: Request, principal: CurrentPrincipal
) -> Response:
    ok = await _service(request).verify(principal.user_id, body.challenge_id, body.code, "enrol")
    if not ok:
        raise _wrong_code()
    # The code came back from the person's own phone: that is the second step.
    await _passed(request, principal)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- in Preferences --------------------------------------------------------------------


@me_router.get("", response_model=MethodsOut)
async def my_methods(request: Request, principal: CurrentPrincipal) -> MethodsOut:
    return await _methods(request, principal)


@me_router.post("/phone", response_model=StartedOut)
async def add_phone(
    body: PhoneIn, request: Request, principal: CurrentPrincipal, sign_in: RecentSignIn
) -> StartedOut:
    service = _service(request)
    if await service.methods(principal.user_id, principal.subject):
        # Only someone who just passed the second step may add another way past it.
        sign_in.require("account.second_step_add")
    return _started(await service.start_enrol(principal.user_id, body.channel, body.number))


@me_router.post("/phone/verify", status_code=status.HTTP_204_NO_CONTENT)
async def verify_phone(body: VerifyIn, request: Request, principal: CurrentPrincipal) -> Response:
    ok = await _service(request).verify(principal.user_id, body.challenge_id, body.code, "enrol")
    if not ok:
        raise _wrong_code()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@me_router.delete("/phone/{channel}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_phone(
    channel: Literal["sms", "whatsapp"],
    request: Request,
    principal: CurrentPrincipal,
    sign_in: RecentSignIn,
) -> Response:
    service = _service(request)
    found = await service.methods(principal.user_id, principal.subject)
    if not any(m.method == channel for m in found):
        raise ProblemError(404, "second_step_method_not_set_up", "that number isn't set up")
    if _required(request) and len(found) == 1:
        raise ProblemError(
            409, "second_step_last_method", "add another way to get codes before removing this"
        )
    sign_in.require("account.second_step_remove")
    await service.remove(principal.user_id, channel)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
