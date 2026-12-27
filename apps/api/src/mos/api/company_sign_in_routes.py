"""Company sign-in for the sign-in pop-up (mos.iam.company_sign_in), before anyone is
signed in: which login-provider organization a work email's company signs in through.

It answers only where to sign in, never whether a person has an account here. Three request
budgets (security round, pub #5):

- per client address, so one visitor can't sweep WorkOS for company domains quickly;
- per client address and domain, so one visitor can't ask about one company over and over;
- per domain, a much larger ceiling, so a handful of visitors can't lock a company's
  people out of their own sign-in, while a crowd still can't hammer one domain.

The client address is the one uvicorn gives (``--proxy-headers``: ``X-Forwarded-For`` is
believed only from ``FORWARDED_ALLOW_IPS``, the web tier). An IPv6 client counts by its /64,
since one host holds a whole /64.
"""

import ipaddress

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from mos.api.http_security import enforce_request_limit, subject_key
from mos.core.errors import ProblemError
from mos.iam import company_sign_in

router = APIRouter(prefix="/api/v1/sign-in/company", tags=["identity"])

# One client: a person types an address or two; a sweep needs many.
CLIENT_LOOKUPS_PER_MINUTE = 20
CLIENT_LOOKUP_BURST = 20
# One client asking about one domain.
LOOKUPS_PER_MINUTE = 10
LOOKUP_BURST = 10
# Everybody asking about one domain: a ceiling far above a company's own sign-in rush.
DOMAIN_LOOKUPS_PER_MINUTE = 600
DOMAIN_LOOKUP_BURST = 300


def client_of(request: Request) -> str:
    """The client's address for the budgets: an IPv6 address by its /64."""
    host = request.client.host if request.client else ""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host or "unknown"
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.IPv6Network((address, 64), strict=False))
    return str(address)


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
    limiter = request.app.state.rate_limiter
    client = client_of(request)
    await enforce_request_limit(
        limiter,
        subject_key("company-sign-in-client", client),
        per_minute=CLIENT_LOOKUPS_PER_MINUTE,
        burst=CLIENT_LOOKUP_BURST,
    )
    await enforce_request_limit(
        limiter,
        subject_key("company-sign-in-client-domain", f"{client}\x00{domain}"),
        per_minute=LOOKUPS_PER_MINUTE,
        burst=LOOKUP_BURST,
    )
    await enforce_request_limit(
        limiter,
        subject_key("company-sign-in", domain),
        per_minute=DOMAIN_LOOKUPS_PER_MINUTE,
        burst=DOMAIN_LOOKUP_BURST,
    )
    found = await directory.organization_for(domain)
    if found is None:
        raise ProblemError(404, "company_sign_in_not_set_up", "no company sign-in for this email")
    return CompanySignInOut(organization_id=found)
