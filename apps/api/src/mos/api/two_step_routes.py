"""Two-step sign-in for the signed-in person (mos.iam.two_step).

GET shows whether it is on and since when. POST /reset removes the person's authenticator
app at the sign-in provider after a fresh sign-in with it, so their next sign-in sets up a
new phone. The reset goes into the activity history of each organization they belong to.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel

from mos.api.deps import CurrentPrincipal, Maker, RecentSignIn
from mos.core.config import Settings
from mos.core.errors import ProblemError
from mos.iam import two_step

router = APIRouter(prefix="/api/v1/me/two-step", tags=["identity"])


class TwoStepOut(BaseModel):
    # False: this app cannot see people's authenticator apps (no provider configured).
    available: bool
    on: bool
    since: datetime | None
    # The sign-in provider asks every sign-in for a code (WorkOS MFA Required).
    required_for_everyone: bool


def _factors(request: Request) -> two_step.SecondFactors:
    factors: two_step.SecondFactors | None = request.app.state.second_factors
    if factors is None:
        raise ProblemError(404, "two_step_not_offered", "two-step sign-in is not shown here")
    return factors


@router.get("", response_model=TwoStepOut)
async def get_two_step(request: Request, principal: CurrentPrincipal) -> TwoStepOut:
    settings: Settings = request.app.state.settings
    factors: two_step.SecondFactors | None = request.app.state.second_factors
    found = await factors.factors(principal.subject) if factors is not None else []
    since = min(f.added_at for f in found) if found else None
    return TwoStepOut(
        available=factors is not None,
        on=bool(found),
        since=datetime.fromtimestamp(since, UTC) if since is not None else None,
        required_for_everyone=settings.step_up_provider_requires_mfa,
    )


@router.post("/reset", status_code=status.HTTP_204_NO_CONTENT)
async def reset(
    request: Request, principal: CurrentPrincipal, maker: Maker, sign_in: RecentSignIn
) -> Response:
    factors = _factors(request)
    if not await factors.factors(principal.subject):
        raise ProblemError(409, "two_step_not_set_up", "no authenticator app to reset")
    # Only someone who just signed in with the code may take the app away.
    sign_in.require("account.two_step_reset")
    removed = await factors.remove_all(principal.subject)
    await two_step.record_reset(maker, principal.user_id, removed)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
