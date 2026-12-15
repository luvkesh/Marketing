"""WhatsApp message templates (backlog 6.6.1).

Reading templates needs ``brand.read``. Submitting one for Meta's review needs
``actions.execute``: one ``whatsapp.template_submit`` request to the Action Gateway decides
it, as that person, and the WhatsAppTemplate workflow submits it. Meta's review arrives with
the account's sync (resource ``message_templates``), which also brings templates made in
WhatsApp Manager.
"""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.whatsapp import templates
from mos.whatsapp.models import TEMPLATE_STATUSES, WhatsAppTemplate

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["whatsapp"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Execute = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
TemplateStatus = Literal[TEMPLATE_STATUSES]  # type: ignore[valid-type]


class WhatsAppTemplateIn(BaseModel):
    account_id: UUID = Field(description="The brand's WhatsApp Business account.")
    adaptation_id: UUID = Field(
        description="An approved WhatsApp broadcast adaptation whose QA passed."
    )
    name: str = Field(
        min_length=1,
        max_length=512,
        description="Lower-case letters, digits and _; unique per language in the account.",
    )
    language: str = Field(min_length=2, max_length=15, examples=["en", "en_US", "hi"])
    category: Literal["MARKETING", "UTILITY"]


class WhatsAppTemplateOut(BaseModel):
    id: UUID
    brand_id: UUID
    integration_account_id: UUID
    adaptation_id: UUID | None = Field(description="None for one made in WhatsApp Manager.")
    name: str
    language: str
    category: str
    components: list[dict[str, Any]] = Field(description="As Meta takes and returns them.")
    status: TemplateStatus
    platform_status: str | None = Field(description="Meta's own word for its status.")
    platform_ref: str | None = Field(description="Meta's id of the template.")
    reason: str | None = Field(description="Why it failed, or Meta's rejection or pause reason.")
    sendable: bool = Field(description="Only an approved template is ever sent.")
    requested_by: UUID | None
    requested_at: datetime | None
    action_request_id: UUID | None = Field(description="The gateway request that decided it.")
    attempts: int
    read_at: datetime | None = Field(description="The newest sync that read it.")
    created_at: datetime
    data_realm: str


def _out(row: WhatsAppTemplate) -> dict[str, Any]:
    return {
        "id": row.id,
        "brand_id": row.brand_id,
        "integration_account_id": row.integration_account_id,
        "adaptation_id": row.adaptation_id,
        "name": row.name,
        "language": row.language,
        "category": row.category,
        "components": list(row.components),
        "status": row.status,
        "platform_status": row.platform_status,
        "platform_ref": row.platform_ref,
        "reason": row.reason,
        "sendable": templates.sendable(row),
        "requested_by": row.requested_by,
        "requested_at": row.requested_at,
        "action_request_id": row.action_request_id,
        "attempts": row.attempts,
        "read_at": row.read_at,
        "created_at": row.created_at,
        "data_realm": row.data_realm,
    }


@router.get("/brands/{brand_id}/whatsapp-templates", response_model=list[WhatsAppTemplateOut])
async def list_whatsapp_templates(
    s: Read,
    maker: Maker,
    account_id: Annotated[UUID | None, Query()] = None,
    adaptation_id: Annotated[
        UUID | None, Query(description="Only the templates made from this content.")
    ] = None,
    status: Annotated[TemplateStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Any:
    """Newest first: ours and those made in WhatsApp Manager."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await templates.listed(
            session,
            s.brand_id,
            account_id=account_id,
            adaptation_id=adaptation_id,
            status=status,
            limit=limit,
            offset=offset,
        )
        return [_out(r) for r in rows]


@router.post(
    "/brands/{brand_id}/whatsapp-templates", response_model=WhatsAppTemplateOut, status_code=201
)
async def submit_whatsapp_template(body: WhatsAppTemplateIn, s: Execute, maker: Maker) -> Any:
    """Makes the template from the adaptation and asks the gateway to submit it. The
    answer is ``queued`` or ``awaiting_approval``, or ``failed`` when the gateway refused
    it. 409 ``adaptation_not_approved``, ``qa_not_passed``, ``account_not_connected``,
    ``template_exists``; 422 ``not_a_broadcast``, ``not_whatsapp``, ``realm_mismatch``,
    ``invalid_name``, ``invalid_language``, ``invalid_category``, ``content_incomplete``,
    ``variables_not_built``, ``media_not_built``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await templates.submit(
            session,
            s.ctx,
            s.brand_id,
            body.account_id,
            templates.TemplateIn(
                adaptation_id=body.adaptation_id,
                name=body.name,
                language=body.language,
                category=body.category,
            ),
        )
        return _out(row)


@router.get(
    "/brands/{brand_id}/whatsapp-templates/{template_id}", response_model=WhatsAppTemplateOut
)
async def get_whatsapp_template(template_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return _out(await templates.get(session, s.brand_id, template_id))
