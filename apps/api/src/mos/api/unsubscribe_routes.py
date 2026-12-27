"""Unsubscribe links (backlog 6.5.4), for the people a campaign reached, who have no
account here: the link's signed token is the only credential (``mos.email.unsubscribe``),
and it grants nothing but reading whose address it is and unsubscribing it.

The web app's page calls these: ``GET`` shows whose address and which brand (changing
nothing, since mail scanners open links), and ``POST`` unsubscribes, from the page's button
or from the one-click POST a mail client sends (RFC 8058). Unsubscribing always works,
also for a suspended organization.
"""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Path, Request
from pydantic import BaseModel, Field

from mos.api.deps import Maker
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import not_found
from mos.email import events, unsubscribe

router = APIRouter(prefix="/api/v1/unsubscribe", tags=["unsubscribe"])
Token = Annotated[str, Path(min_length=10, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")]


class UnsubscribeIn(BaseModel):
    one_click: bool = Field(
        default=False, description="True for a mail client's one-click POST (RFC 8058)."
    )


class UnsubscribeOut(BaseModel):
    brand: str
    organization: str = Field(
        default="", description="The organization: unsubscribing stops email from all its brands."
    )
    address: str = Field(description="The address, most of it hidden.")
    unsubscribed: bool
    can_rejoin: bool = Field(
        default=False,
        description="Unsubscribed by their own choice only, so 'Subscribe me again' can work "
        "(not a bounce, a spam complaint or a person's do-not-contact entry).",
    )
    test: bool = Field(
        default=False,
        description="The link of a test copy a team member sent themselves: it changes nothing.",
    )


def _named(request: Request, token: str) -> tuple[UUID, UUID]:
    settings: Settings = request.app.state.settings
    found = unsubscribe.read(settings.unsubscribe_token_key, token)
    if found is None:
        raise not_found("unsubscribe link")
    return found


def _out(found: events.Unsubscribe) -> dict[str, Any]:
    return {
        "brand": found.brand,
        "organization": found.organization,
        "address": found.address,
        "unsubscribed": found.unsubscribed,
        "can_rejoin": found.can_rejoin,
        "test": found.test,
    }


@router.get("/{token}", response_model=UnsubscribeOut)
async def read_unsubscribe_link(token: Token, request: Request, maker: Maker) -> Any:
    """Whose address the link is for and whether it is unsubscribed already. 404 for a link
    that is not ours."""
    org_id, message_id = _named(request, token)
    async with tenant_session(OrgContext(org_id, "system", None), maker) as session:
        return _out(await events.look(session, message_id))


@router.post("/{token}", response_model=UnsubscribeOut)
async def unsubscribe_by_link(
    token: Token, body: UnsubscribeIn, request: Request, maker: Maker
) -> Any:
    """Opts the address out of the brand's email and suppresses it for the organization;
    again changes nothing."""
    org_id, message_id = _named(request, token)
    async with tenant_session(OrgContext(org_id, "system", None), maker) as session:
        found = await events.unsubscribe(
            session, OrgContext(org_id, "system", None), message_id, one_click=body.one_click
        )
        return _out(found)


@router.post("/{token}/resubscribe", response_model=UnsubscribeOut)
async def resubscribe_by_link(token: Token, request: Request, maker: Maker) -> Any:
    """The person takes their unsubscribe back ("Subscribe me again"): their earlier yes
    stands again. A bounce, a spam complaint or an address a person put on the do-not-contact
    list stays unsubscribed; ``unsubscribed`` in the answer says which."""
    org_id, message_id = _named(request, token)
    ctx = OrgContext(org_id, "system", None)
    async with tenant_session(ctx, maker) as session:
        return _out(await events.resubscribe(session, ctx, message_id))
