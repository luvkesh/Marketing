from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from mos.core.money import CurrencyCode
from mos.core.names import visible_name
from mos.core.places import known_country

CountryCode = Annotated[str, Field(pattern=r"^[A-Z]{2}$"), AfterValidator(known_country)]

RoleName = Literal["owner", "admin", "marketer", "approver", "analyst", "viewer"]
# A member's role: a built-in one, or "custom" with the organization's own role (9.1.2).
MemberRoleName = Literal["owner", "admin", "marketer", "approver", "analyst", "viewer", "custom"]


def _known_zone(value: str) -> str:
    """A brand's time zone is used on every dated page: one Python cannot load would turn
    each of them into a server error later, so it is refused when it is set."""
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"unknown time zone {value!r}") from None
    return value


# A name of only spaces passes min_length and shows as a blank in every list.
Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(visible_name),
]
TimeZone = Annotated[str, Field(min_length=1, max_length=64), AfterValidator(_known_zone)]
Language = Annotated[
    str, Field(min_length=2, max_length=16, pattern=r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
]


class OrmModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class OrganizationOut(OrmModel):
    id: UUID
    name: str
    legal_name: str | None
    default_currency: str
    country: str
    region: str
    status: str
    data_realm: str
    second_approver: bool = Field(
        default=False,
        description="Someone other than the writer approves content, except a Super Admin"
        " (ADR-047).",
    )


class SecondApproverIn(BaseModel):
    required: bool = Field(
        description="Ask for someone other than the writer to approve content (briefs, main"
        " versions, posts), except a Super Admin. Turning it off asks for a recent sign-in"
        " code."
    )


class OrganizationCreate(BaseModel):
    name: Name
    brand_name: Name
    default_currency: CurrencyCode = "INR"
    country: CountryCode = "IN"
    timezone: TimeZone = "Asia/Kolkata"


class OrganizationUpdate(BaseModel):
    name: Name | None = None
    legal_name: str | None = Field(default=None, max_length=300)
    default_currency: CurrencyCode | None = None
    country: CountryCode | None = None

    @model_validator(mode="after")
    def _required_stay_set(self) -> "OrganizationUpdate":
        # Leaving a field out keeps it; sending null for one the organization must have
        # would break the row (NOT NULL), so it is refused here instead.
        for field in ("name", "default_currency", "country"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be empty")
        return self


class BrandOut(OrmModel):
    id: UUID
    organization_id: UUID
    name: str
    timezone: str
    default_language: str
    status: str


class BrandCreate(BaseModel):
    name: Name
    timezone: TimeZone = "Asia/Kolkata"
    default_language: Language = "en-IN"


class BrandUpdate(BaseModel):
    """A brand's own clock and language. Leaving a field out keeps it."""

    timezone: TimeZone | None = None
    default_language: Language | None = None

    @model_validator(mode="after")
    def _required_stay_set(self) -> "BrandUpdate":
        for field in ("timezone", "default_language"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be empty")
        return self


class MembershipSummary(BaseModel):
    organization_id: UUID
    organization_name: str
    role: MemberRoleName


class MyMembership(MembershipSummary):
    # "suspended" while the platform operator has closed the organization.
    organization_status: Literal["active", "suspended"]
    # The organization's own role's name when ``role`` is "custom" (None for built-in roles
    # or a retired own role).
    role_name: str | None = None
    # Every permission the member holds here (built-in matrix or own role), sorted. Pages use
    # it to show only the controls the member can use; the API still checks every request.
    permissions: list[str] = Field(default_factory=list)
    # The brands the member works on, or None for every brand. Organization-wide changes
    # (adding brands, currency, country, plan, every-brand pauses and AI permissions) are
    # only for members on every brand.
    brand_ids: list[UUID] | None = None


class MeOut(BaseModel):
    id: UUID
    email: str
    # The name the person goes by in the team, when they or their sign-in gave one.
    name: str | None = None
    memberships: list[MyMembership]


class MyNameIn(BaseModel):
    # Blank clears it; spaces are tidied and the length checked by the service.
    name: str | None = Field(default=None, max_length=400)


class MemberOut(BaseModel):
    id: UUID
    user_id: UUID
    email: str
    name: str | None
    role: MemberRoleName
    status: str
    brand_ids: list[UUID] | None
    # Set when role is "custom".
    custom_role_id: UUID | None = None
    custom_role_name: str | None = None


class MemberUpdate(BaseModel):
    # A built-in role, or custom_role_id for one of the organization's roles; not both.
    role: RoleName | None = None
    custom_role_id: UUID | None = None
    status: Literal["active", "revoked"] | None = None
    brand_ids: list[UUID] | None = Field(default=None, max_length=200)


class InvitationCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    role: RoleName
    # Omitted or null: all brands.
    brand_ids: list[UUID] | None = Field(default=None, max_length=200)


class InvitationOut(BaseModel):
    id: UUID
    email: str
    role: RoleName
    brand_ids: list[UUID] | None
    # pending: can be accepted; expired: past expires_at, can only be withdrawn or replaced.
    status: Literal["pending", "expired", "accepted", "revoked"]
    invited_by_email: str | None
    created_at: datetime
    expires_at: datetime


class InvitationCreated(BaseModel):
    invitation: InvitationOut
    # The invitation's secret, shown only in this answer: the link to share carries it.
    token: str
    # True when this replaced an open invitation to the same address (its link no longer works).
    replaced: bool = False


class InvitationToken(BaseModel):
    organization_id: UUID
    invitation_id: UUID
    token: str = Field(min_length=20, max_length=200)


class InvitationPreviewOut(BaseModel):
    organization_id: UUID
    organization_name: str
    email: str
    role: RoleName
    brand_names: list[str] | None
    invited_by_email: str | None
    expires_at: datetime
    for_signed_in_person: bool


class AuditEventOut(OrmModel):
    seq: int
    occurred_at: datetime
    actor_type: str
    actor_id: UUID | None
    action: str
    entity_type: str
    entity_id: UUID | None
    data: dict[str, Any]
    hash: str
    # What the entry is about, read now and not part of the hashed entry: an invitation's
    # address, a brand's or the organization's name. Entries keep no personal data of their
    # own, so none outlives the organization's purge (security round three).
    about: dict[str, str] | None = None


class AuditPage(BaseModel):
    items: list[AuditEventOut]
    next_after_seq: int | None
    # Set on a newest-first page when older entries remain: pass it as ``before_seq``.
    next_before_seq: int | None = None


class ChainReportOut(BaseModel):
    ok: bool
    events_checked: int
    first_broken_seq: int | None


# --- custom roles (backlog 9.1.2) ----------------------------------------------------------


class BuiltInRoleOut(BaseModel):
    name: RoleName
    permissions: list[str]
    # Granting it needs a recent sign-in with a second factor.
    privileged: bool


class CustomRoleOut(BaseModel):
    id: UUID
    name: str
    version: int
    permissions: list[str]
    status: Literal["active", "archived"]
    privileged: bool
    created_at: datetime
    updated_at: datetime
    # Whether the caller may change or retire it: they can manage members, hold every
    # permission it gives, and (when limited to some brands) everyone holding it works on
    # brands among theirs. The API checks again on every change.
    editable: bool = False


class CustomRoleVersionOut(BaseModel):
    version: int
    change: Literal["created", "updated", "archived"]
    name: str
    permissions: list[str]
    status: Literal["active", "archived"]
    created_by: UUID
    created_at: datetime


class CustomRoleDetail(CustomRoleOut):
    versions: list[CustomRoleVersionOut]


class RolesOut(BaseModel):
    built_in: list[BuiltInRoleOut]
    custom: list[CustomRoleOut]
    # Every permission a custom role may hold (never the owner-only ones).
    grantable_permissions: list[str]
    # The reads every own role holds, whatever else it gives (shown ticked and fixed).
    base_permissions: list[str] = Field(default_factory=list)


class CustomRoleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    permissions: list[str] = Field(min_length=1, max_length=100)


class CustomRoleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    permissions: list[str] | None = Field(default=None, min_length=1, max_length=100)
