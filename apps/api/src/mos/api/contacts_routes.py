"""A brand's contacts, their consent and the organization's suppression list (backlog
6.5.1, 6.5.2).

Contacts are people's details: reading them needs ``contacts.read`` and changing them
``contacts.manage`` (owners, admins and marketers). Audit events never carry an address.
"""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.contacts import imports, service
from mos.contacts.models import MAX_TAG, MAX_TAGS, ConsentEvent, Contact, Suppression
from mos.core.db import tenant_session

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["contacts"])
Read = Annotated[BrandScope, Depends(brand_scope("contacts.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("contacts.manage"))]
Channel = Literal["email", "whatsapp"]
CallingCode = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,2}$")]
Tag = Annotated[str, Field(min_length=1, max_length=MAX_TAG)]
Realm = Literal["live", "demo"]
REALM_NOTE = (
    "demo: a sample contact for trying the simulated email provider. Campaigns through a "
    "demo account reach demo contacts only, and live campaigns never reach them."
)


class ConsentIn(BaseModel):
    channel: Channel
    status: Literal["opted_in", "opted_out"]
    method: Literal["manual", "form", "double_opt_in"] = Field(
        description="manual: a person told you; form: a sign-up form; double_opt_in: they "
        "confirmed by a link sent to them."
    )
    evidence: str = Field(
        default="",
        max_length=service.MAX_EVIDENCE,
        description="How we know: the form, the checkbox, the event. Required to opt in.",
    )
    notice_version: str | None = Field(
        default=None,
        max_length=service.MAX_NOTICE,
        description="The privacy notice they agreed to. Required to opt in.",
    )
    occurred_at: datetime | None = Field(
        default=None, description="When they agreed or withdrew; now when not given."
    )

    def to_service(self) -> service.ConsentIn:
        return service.ConsentIn(
            self.channel,
            self.status,
            self.method,
            self.evidence,
            self.occurred_at,
            self.notice_version,
        )


class ContactIn(BaseModel):
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    name: str | None = Field(default=None, max_length=service.MAX_NAME)
    tags: list[Tag] = Field(default_factory=list, max_length=MAX_TAGS)
    consent: list[ConsentIn] = Field(default_factory=list, max_length=4)
    default_calling_code: CallingCode = Field(
        default="91", description="For a phone number given without its country code."
    )
    data_realm: Realm = Field(default="live", description=REALM_NOTE)


class ContactUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=service.MAX_NAME)
    tags: list[Tag] | None = Field(default=None, max_length=MAX_TAGS)


class ConsentOut(BaseModel):
    id: UUID
    channel: Channel
    status: Literal["opted_in", "opted_out"]
    method: str
    evidence: str
    notice_version: str | None
    occurred_at: datetime
    recorded_at: datetime
    source_ref: str | None


class ChannelStateOut(BaseModel):
    reachable: bool
    why: Literal["no_address", "no_consent", "opted_out", "suppressed"] | None = Field(
        description="Why the contact cannot be reached on this channel now."
    )
    consent: ConsentOut | None = Field(description="The newest consent event, which decides.")
    suppressed: str | None = Field(description="The suppression reason, when suppressed.")


class ContactOut(BaseModel):
    id: UUID
    email: str | None
    phone: str | None
    name: str | None
    tags: list[str]
    source: str
    data_realm: str
    channels: dict[str, ChannelStateOut]
    created_at: datetime


class ContactDetailOut(ContactOut):
    history: list[ConsentOut] = Field(description="Every consent event, newest first.")


class SummaryOut(BaseModel):
    total: int
    reachable: dict[str, int] = Field(description="Contacts each channel can reach now.")
    tags: dict[str, int] = Field(description="The 100 most used tags and their contacts.")


class ImportIn(BaseModel):
    csv: str = Field(
        min_length=1,
        description="The file's text. Columns: email, phone, name, tags, email_opt_in_at, "
        "whatsapp_opt_in_at, consent_evidence, notice_version.",
    )
    notice_version: str | None = Field(
        default=None,
        max_length=service.MAX_NOTICE,
        description="The notice every row agreed to, unless its own column says otherwise.",
    )
    tags: list[Tag] = Field(
        default_factory=list, max_length=5, description="Added to every contact in the file."
    )
    default_calling_code: CallingCode = "91"
    data_realm: Realm = Field(default="live", description=f"For new contacts. {REALM_NOTE}")


class RowProblemOut(BaseModel):
    line: int
    reason: str


class ImportOut(BaseModel):
    import_id: UUID
    rows: int
    created: int
    updated: int
    unchanged: int
    consented: dict[str, int] = Field(description="New opt-ins recorded, by channel.")
    without_evidence: int = Field(
        description="Rows with an opt-in date but no evidence or notice: imported, not "
        "reachable until consent is recorded."
    )
    suppressed: int = Field(description="Rows whose address is on the suppression list.")
    invalid: list[RowProblemOut] = Field(description="The first 100 rows skipped, and why.")
    invalid_count: int
    ignored_columns: list[str]


class SuppressIn(BaseModel):
    channel: Channel
    address: str = Field(
        min_length=3, max_length=320, description="An email address, or a phone number."
    )
    note: str = Field(min_length=1, max_length=180, description="Why it is suppressed.")
    default_calling_code: CallingCode = "91"


class SuppressionOut(BaseModel):
    id: UUID
    channel: Channel
    reason: str
    source: str
    created_at: datetime
    contact: ContactOut | None = Field(
        description="The brand's contact with this address, when there is one; the list "
        "keeps a keyed hash, not the address."
    )


class SuppressedOut(BaseModel):
    added: bool = Field(description="False when the address was suppressed already.")


def _consent(row: ConsentEvent) -> dict[str, Any]:
    return {
        "id": row.id,
        "channel": row.channel,
        "status": row.status,
        "method": row.method,
        "evidence": row.evidence,
        "notice_version": row.notice_version,
        "occurred_at": row.occurred_at,
        "recorded_at": row.recorded_at,
        "source_ref": row.source_ref,
    }


def _contact(row: Contact, channels: dict[str, service.ChannelState]) -> dict[str, Any]:
    return {
        "id": row.id,
        "email": row.email,
        "phone": row.phone,
        "name": row.name,
        "tags": row.tags,
        "source": row.source,
        "data_realm": row.data_realm,
        "channels": {
            channel: {
                "reachable": state.reachable,
                "why": state.why,
                "consent": _consent(state.consent) if state.consent is not None else None,
                "suppressed": state.suppressed,
            }
            for channel, state in channels.items()
        },
        "created_at": row.created_at,
    }


def _suppression(row: Suppression, contact: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "id": row.id,
        "channel": row.channel,
        "reason": row.reason,
        "source": row.source,
        "created_at": row.created_at,
        "contact": contact,
    }


@router.get("/brands/{brand_id}/contacts", response_model=list[ContactOut])
async def list_contacts(
    s: Read,
    maker: Maker,
    tag: Annotated[str | None, Query(max_length=MAX_TAG)] = None,
    reachable_on: Channel | None = None,
    q: Annotated[
        str | None,
        Query(max_length=320, description="An exact email address or phone number."),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> Any:
    """Newest first. ``reachable_on`` keeps only contacts that channel can reach now."""
    async with tenant_session(s.ctx, maker) as session:
        if q:
            found = await service.find(session, s.ctx, s.brand_id, q)
            rows = [found] if found is not None else []
        else:
            rows = await service.listed(
                session,
                s.brand_id,
                tag=tag,
                reachable_on=reachable_on,
                limit=limit,
                offset=offset,
            )
        state = await service.states(session, rows)
        return [_contact(row, state[row.id]) for row in rows]


@router.post("/brands/{brand_id}/contacts", response_model=ContactDetailOut, status_code=201)
async def add_contact(body: ContactIn, s: Manage, maker: Maker) -> Any:
    """409 ``contact_exists`` when the brand has a contact with this address already."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.add(
            session,
            s.ctx,
            s.brand_id,
            service.ContactIn(
                body.email,
                body.phone,
                body.name,
                tuple(body.tags),
                tuple(c.to_service() for c in body.consent),
                body.default_calling_code,
            ),
            realm=body.data_realm,
        )
        state = await service.states(session, [row])
        history = await service.history(session, row)
        return {**_contact(row, state[row.id]), "history": [_consent(e) for e in history]}


@router.get("/brands/{brand_id}/contacts/summary", response_model=SummaryOut)
async def contacts_summary(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        found = await service.summary(session, s.brand_id)
        return {"total": found.total, "reachable": found.reachable, "tags": found.tags}


@router.post("/brands/{brand_id}/contacts/import", response_model=ImportOut)
async def import_contacts(body: ImportIn, s: Manage, maker: Maker) -> Any:
    """A CSV file's contacts. An opt-in needs its evidence and a notice version; a file
    never removes consent or lifts a suppression. 413 ``file_too_large``,
    ``too_many_rows``; 422 ``address_column_required``, ``unreadable_file``."""
    async with tenant_session(s.ctx, maker) as session:
        result = await imports.run(
            session,
            s.ctx,
            s.brand_id,
            body.csv,
            notice_version=body.notice_version,
            tags=body.tags,
            default_calling_code=body.default_calling_code,
            realm=body.data_realm,
        )
        return {
            "import_id": result.import_id,
            "rows": result.rows,
            "created": result.created,
            "updated": result.updated,
            "unchanged": result.unchanged,
            "consented": result.consented,
            "without_evidence": result.without_evidence,
            "suppressed": result.suppressed,
            "invalid": [{"line": p.line, "reason": p.reason} for p in result.invalid],
            "invalid_count": result.invalid_count,
            "ignored_columns": result.ignored_columns,
        }


@router.get("/brands/{brand_id}/contacts/{contact_id}", response_model=ContactDetailOut)
async def get_contact(contact_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await service.get(session, s.brand_id, contact_id)
        state = await service.states(session, [row])
        history = await service.history(session, row)
        return {**_contact(row, state[row.id]), "history": [_consent(e) for e in history]}


@router.patch("/brands/{brand_id}/contacts/{contact_id}", response_model=ContactDetailOut)
async def update_contact(contact_id: UUID, body: ContactUpdate, s: Manage, maker: Maker) -> Any:
    """Name and tags; a contact's addresses never change."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.get(session, s.brand_id, contact_id)
        await service.update(session, s.ctx, row, name=body.name, tags=body.tags)
        state = await service.states(session, [row])
        history = await service.history(session, row)
        return {**_contact(row, state[row.id]), "history": [_consent(e) for e in history]}


@router.post(
    "/brands/{brand_id}/contacts/{contact_id}/consent",
    response_model=ContactDetailOut,
    status_code=201,
)
async def record_consent(contact_id: UUID, body: ConsentIn, s: Manage, maker: Maker) -> Any:
    """Appends a consent event. An opt-out also suppresses the address for the whole
    organization. 409 ``no_address``; 422 ``consent_evidence_required``,
    ``consent_in_future``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.get(session, s.brand_id, contact_id)
        await service.record_consent(session, s.ctx, row, body.to_service())
        state = await service.states(session, [row])
        history = await service.history(session, row)
        return {**_contact(row, state[row.id]), "history": [_consent(e) for e in history]}


@router.get("/brands/{brand_id}/suppressions", response_model=list[SuppressionOut])
async def list_suppressions(
    s: Read,
    maker: Maker,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> Any:
    """The organization's suppression list, newest first."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await service.suppressions(session, s.brand_id, limit=limit, offset=offset)
        contacts = [c for _, c in rows if c is not None]
        state = await service.states(session, contacts)
        return [
            _suppression(row, _contact(c, state[c.id]) if c is not None else None)
            for row, c in rows
        ]


@router.post("/brands/{brand_id}/suppressions", response_model=SuppressedOut, status_code=201)
async def suppress(body: SuppressIn, s: Manage, maker: Maker) -> Any:
    """Never send marketing to this address on this channel, in any of the organization's
    brands. 422 ``invalid_email`` or ``invalid_phone``."""
    async with tenant_session(s.ctx, maker) as session:
        added = await service.suppress_address(
            session,
            s.ctx,
            s.brand_id,
            body.channel,
            body.address,
            body.note,
            body.default_calling_code,
        )
        return {"added": added}
