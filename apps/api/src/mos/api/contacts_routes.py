"""A brand's contacts, their consent and the organization's suppression list (backlog
6.5.1, 6.5.2).

Contacts are people's details: reading them needs ``contacts.read`` and changing them
``contacts.manage`` (owners, admins and marketers); downloading them as a file needs
``contacts.export`` (owners and admins). Audit events never carry an address.
"""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.commerce.customers import org_calling_code
from mos.contacts import export, imports, service
from mos.contacts.models import MAX_TAG, MAX_TAGS, ConsentEvent, Contact, Suppression
from mos.core.db import tenant_session
from mos.leads import timeline
from mos.tenancy.models import Brand
from mos.vault.secrets import Keyring, opened

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["contacts"])
Read = Annotated[BrandScope, Depends(brand_scope("contacts.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("contacts.manage"))]
Export = Annotated[BrandScope, Depends(brand_scope("contacts.export"))]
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
    default_calling_code: CallingCode | None = Field(
        default=None,
        description="For a phone number given without its country code; the "
        "organization's country's code when not given.",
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
    suppressed_by_person: bool = Field(
        default=False,
        description="True when a person recorded the email stop that suppressed the address "
        "(asked by phone), not the unsubscribe link. Read from the suppression, not from "
        "the newest consent.",
    )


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


class DemoSummaryOut(BaseModel):
    total: int
    reachable: dict[str, int]
    tags: dict[str, int] = Field(
        default_factory=dict, description="The 100 most used tags and their sample contacts."
    )


class SummaryOut(BaseModel):
    total: int = Field(description="Live contacts: sample (demo) contacts are not counted.")
    reachable: dict[str, int] = Field(description="Live contacts each channel can reach now.")
    tags: dict[str, int] = Field(description="The 100 most used tags and their live contacts.")
    demo: DemoSummaryOut = Field(
        description="Sample (demo) contacts, counted apart: they never add to live counts."
    )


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
    default_calling_code: CallingCode | None = Field(
        default=None, description="The organization's country's code when not given."
    )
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
    repeated: int = Field(
        description="Rows naming a contact an earlier row of the same file named, merged into "
        "it. rows = created + updated + unchanged + repeated + invalid_count."
    )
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
    default_calling_code: CallingCode | None = Field(
        default=None, description="The organization's country's code when not given."
    )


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


class LiftIn(BaseModel):
    note: str = Field(
        min_length=service.MIN_PROOF,
        max_length=500,
        description="What shows the customer wants to hear from the brand again (the proof).",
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
                "suppressed_by_person": state.suppressed_by_person,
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


SEARCH_NOTE = (
    "Part of a name or an email address, or four or more digits of a phone number; case ignored."
)


class ContactFilter(BaseModel):
    q: str | None = Field(default=None, max_length=service.MAX_QUERY, description=SEARCH_NOTE)
    tag: str | None = Field(default=None, max_length=MAX_TAG)
    reachable_on: Channel | None = Field(
        default=None, description="Only contacts this channel can reach now."
    )
    unreachable_on: Channel | None = Field(
        default=None,
        description="Only contacts this channel cannot reach now (no address, no consent, "
        "opted out or suppressed).",
    )
    data_realm: Realm | None = Field(
        default=None,
        description="Only live or only sample (demo) contacts, as the summary counts them; "
        "none: both.",
    )

    def to_service(self) -> service.Filter:
        return service.Filter(
            self.q, self.tag, self.reachable_on, self.unreachable_on, self.data_realm
        )


def _filter(
    tag: Annotated[str | None, Query(max_length=MAX_TAG)] = None,
    reachable_on: Channel | None = None,
    unreachable_on: Channel | None = None,
    q: Annotated[str | None, Query(max_length=service.MAX_QUERY, description=SEARCH_NOTE)] = None,
    data_realm: Annotated[
        Realm | None,
        Query(description="Only live or only sample (demo) contacts; none: both."),
    ] = None,
) -> service.Filter:
    return service.Filter(q, tag, reachable_on, unreachable_on, data_realm)


Filtered = Annotated[service.Filter, Depends(_filter)]


@router.get("/brands/{brand_id}/contacts", response_model=list[ContactOut])
async def list_contacts(
    s: Read,
    maker: Maker,
    where: Filtered,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> Any:
    """Newest first, narrowed by the search, a tag and who each channel can reach now."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await service.listed(session, s.brand_id, where=where, limit=limit, offset=offset)
        state = await service.states(session, rows)
        return [_contact(row, state[row.id]) for row in rows]


class CountOut(BaseModel):
    count: int


@router.get("/brands/{brand_id}/contacts/count", response_model=CountOut)
async def count_contacts(s: Read, maker: Maker, where: Filtered) -> Any:
    """How many contacts the same filters as the list cover."""
    async with tenant_session(s.ctx, maker) as session:
        return {"count": await service.counted(session, s.brand_id, where)}


class RetagIn(BaseModel):
    contact_ids: list[UUID] | None = Field(
        default=None,
        max_length=service.MAX_BULK_IDS,
        description="These contacts (at most 500). Give this or ``matching``.",
    )
    matching: ContactFilter | None = Field(
        default=None,
        description="Every contact these filters cover (at most 10,000). Give this or "
        "``contact_ids``.",
    )
    add: list[Tag] = Field(default_factory=list, max_length=MAX_TAGS)
    remove: list[Tag] = Field(default_factory=list, max_length=MAX_TAGS)


class RetagOut(BaseModel):
    matched: int
    changed: int
    unchanged: int
    too_many_tags: int = Field(description=f"Left as they were: more than {MAX_TAGS} tags.")
    not_found: int = Field(description="Ids given that are not this brand's contacts.")


@router.post("/brands/{brand_id}/contacts/tags", response_model=RetagOut)
async def retag_contacts(body: RetagIn, s: Manage, maker: Maker) -> Any:
    """Adds and removes tags on many contacts at once. 413 ``too_many_contacts`` when the
    filters cover more than 10,000; 422 when a tag is both added and removed, or neither
    or both of ``contact_ids`` and ``matching`` are given."""
    async with tenant_session(s.ctx, maker) as session:
        done = await service.retag(
            session,
            s.ctx,
            s.brand_id,
            add=body.add,
            remove=body.remove,
            ids=body.contact_ids,
            where=body.matching.to_service() if body.matching is not None else None,
        )
        return {
            "matched": done.matched,
            "changed": done.changed,
            "unchanged": done.unchanged,
            "too_many_tags": done.too_many_tags,
            "not_found": done.not_found,
        }


@router.get(
    "/brands/{brand_id}/contacts/export",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "The contacts as CSV."}},
)
async def export_contacts(s: Export, maker: Maker, where: Filtered) -> Response:
    """The contacts the filters cover as a CSV file, newest first, in the import's columns
    then each channel's status now. At most 50,000 (413 ``too_many_contacts``). Audited
    (``contacts.exported``, no addresses)."""
    async with tenant_session(s.ctx, maker) as session:
        # Times in the brand's own zone, as every page shows them (still with their offset).
        zone = await session.scalar(select(Brand.timezone).where(Brand.id == s.brand_id))
        text, rows = await export.export(session, s.ctx, s.brand_id, where, time_zone=zone or "UTC")
    return Response(
        content=text.encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="contacts.csv"',
            "X-Contact-Rows": str(rows),
            "Cache-Control": "no-store",
        },
    )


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
                body.default_calling_code or await org_calling_code(session, s.ctx.org_id),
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
        demo = await service.summary(session, s.brand_id, "demo")
        return {
            "total": found.total,
            "reachable": found.reachable,
            "tags": found.tags,
            "demo": {"total": demo.total, "reachable": demo.reachable, "tags": demo.tags},
        }


@router.post("/brands/{brand_id}/contacts/import", response_model=ImportOut)
async def import_contacts(body: ImportIn, s: Manage, maker: Maker) -> Any:
    """A CSV file's contacts. An opt-in needs its evidence and a notice version; a file
    never removes consent or lifts a suppression. 413 ``file_too_large``,
    ``too_many_rows``; 422 ``address_column_required``, ``unreadable_file``."""
    async with tenant_session(s.ctx, maker) as session:
        # Dates in the file without a zone are the brand's days, as in an orders import.
        zone = await session.scalar(select(Brand.timezone).where(Brand.id == s.brand_id))
        result = await imports.run(
            session,
            s.ctx,
            s.brand_id,
            body.csv,
            notice_version=body.notice_version,
            tags=body.tags,
            default_calling_code=body.default_calling_code
            or await org_calling_code(session, s.ctx.org_id),
            realm=body.data_realm,
            time_zone=zone or "UTC",
        )
        return {
            "import_id": result.import_id,
            "rows": result.rows,
            "created": result.created,
            "updated": result.updated,
            "unchanged": result.unchanged,
            "repeated": result.repeated,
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
            body.default_calling_code or await org_calling_code(session, s.ctx.org_id),
        )
        return {"added": added}


@router.post("/brands/{brand_id}/suppressions/{suppression_id}/lift", response_model=SuppressionOut)
async def lift_suppression(suppression_id: UUID, body: LiftIn, s: Manage, maker: Maker) -> Any:
    """Takes an address off the do-not-contact list, with a note of proof; the entry is
    kept with who lifted it and why. Consent is unchanged: marketing reaches the customer
    again only after they agree again. 404 ``not_found``; 409 ``already_lifted``,
    ``not_liftable`` (a bounce or a spam complaint stays)."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.lift_suppression(session, s.ctx, suppression_id, body.note)
        return _suppression(row, None)


class TimelineItemOut(BaseModel):
    at: datetime
    kind: timeline.Kind
    title: str = Field(description="What happened, in words.")
    detail: str | None
    channel: Channel | None
    status: str | None
    ref_type: str | None = Field(description="The record it comes from.")
    ref_id: UUID | None
    value_minor: int | None = Field(description="Orders and bookings: integer minor units.")
    currency: str | None


class OrderTotalOut(BaseModel):
    currency: str
    orders: int
    gross_minor: int
    refunded_minor: int
    net_minor: int
    first_at: datetime
    last_at: datetime
    classification: Literal["measured"] = "measured"


ORDERS_NOTE = (
    "Orders are matched by the contact's email address or phone number. An order named only "
    "by your own customer id is not shown."
)
# A sample contact is matched only with sample orders, never with the shop's real ones (t5-7).
SAMPLE_ORDERS_NOTE = (
    "This is a sample contact, so only sample (demo) orders are matched to it, by its email "
    "address or phone number. Your shop's real orders never are."
)


class TimelineOut(BaseModel):
    items: list[TimelineItemOut] = Field(description="Newest first.")
    orders: list[OrderTotalOut] = Field(
        description="The contact's orders by currency (never added across currencies)."
    )
    orders_matchable: bool = Field(
        description="False when no order has named a customer yet, so none can be matched."
    )
    orders_note: str = Field(default=ORDERS_NOTE)


@router.get("/brands/{brand_id}/contacts/{contact_id}/timeline", response_model=TimelineOut)
async def contact_timeline(
    contact_id: UUID,
    s: Read,
    maker: Maker,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=timeline.MAX_ITEMS)] = 100,
) -> Any:
    """What the brand and the person did, newest first: added, consent, emails, WhatsApp
    broadcasts, messages and replies, bookings started and orders."""
    keyring: Keyring = request.app.state.secret_keyring
    async with tenant_session(s.ctx, maker) as session:
        row = await service.get(session, s.brand_id, contact_id)
        key = await opened(session, keyring, "customer_ref_key")
        found = await timeline.of_contact(session, row, key, limit=limit)
        return {
            "items": [
                {
                    "at": i.at,
                    "kind": i.kind,
                    "title": i.title,
                    "detail": i.detail,
                    "channel": i.channel,
                    "status": i.status,
                    "ref_type": i.ref_type,
                    "ref_id": i.ref_id,
                    "value_minor": i.value_minor,
                    "currency": i.currency,
                }
                for i in found.items
            ],
            "orders": [
                {
                    "currency": t.currency,
                    "orders": t.orders,
                    "gross_minor": t.gross_minor,
                    "refunded_minor": t.refunded_minor,
                    "net_minor": t.net_minor,
                    "first_at": t.first_at,
                    "last_at": t.last_at,
                }
                for t in found.orders
            ],
            "orders_matchable": found.orders_matchable,
            "orders_note": SAMPLE_ORDERS_NOTE if row.data_realm == "demo" else ORDERS_NOTE,
        }
