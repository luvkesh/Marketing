"""Company sign-in for the sign-in pop-up (mos.iam.company_sign_in), before anyone is
signed in: which login-provider organization a work email's company signs in through.

It answers only where to sign in, never whether a person has an account here. Each email
domain has its own small request budget, so the route can't be used to sweep WorkOS for
company domains quickly.
"""

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from mos.api.http_security import enforce_request_limit, subject_key
from mos.core.errors import ProblemError
from mos.iam import company_sign_in

router = APIRouter(prefix="/api/v1/sign-in/company", tags=["identity"])

LOOKUPS_PER_MINUTE = 10
LOOKUP_BURST = 10


class CompanySignInIn(BaseModel):
    email: str = Field(min_length=3, max_length=254, description="The person's work email.")


class CompanySignInOut(BaseModel):
    organization_id: str = Field(description="The login provider's organization to sign in at.")


@router.post("", response_model=CompanySignInOut)
async def find_company_sign_in(body: CompanySignInIn, request: Request) -> CompanySignInOut:
    """The company sign-in for this email's domain. 404 ``company_sign_in_not_set_up`` when
    the company has none (or the address is not an email), 404
    ``company_sign_in_not_offered`` when this deployment offers no company sign-in."""
    directory: company_sign_in.CompanyDirectory | None = request.app.state.company_directory
    if directory is None:
        raise ProblemError(404, "company_sign_in_not_offered", "company sign-in is not offered")
    domain = company_sign_in.domain_of(body.email)
    if domain is None:
        raise ProblemError(404, "company_sign_in_not_set_up", "no company sign-in for this email")
    await enforce_request_limit(
        request.app.state.rate_limiter,
        subject_key("company-sign-in", domain),
        per_minute=LOOKUPS_PER_MINUTE,
        burst=LOOKUP_BURST,
    )
    found = await directory.organization_for(domain)
    if found is None:
        raise ProblemError(404, "company_sign_in_not_set_up", "no company sign-in for this email")
    return CompanySignInOut(organization_id=found)
