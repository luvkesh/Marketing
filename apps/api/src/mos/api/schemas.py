from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

RoleName = Literal["owner", "admin", "marketer", "approver", "analyst", "viewer"]
# A member's role: a built-in one, or "custom" with the organization's own role (9.1.2).
MemberRoleName = Literal["owner", "admin", "marketer", "approver", "analyst", "viewer", "custom"]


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


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    brand_name: str = Field(min_length=1, max_length=200)
    default_currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    country: str = Field(default="IN", pattern=r"^[A-Z]{2}$")
    timezone: str = "Asia/Kolkata"


class OrganizationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    legal_name: str | None = Field(default=None, max_length=300)
    default_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    country: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")


class BrandOut(OrmModel):
    id: UUID
    organization_id: UUID
    name: str
    timezone: str
    default_language: str
    status: str


class BrandCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    timezone: str = "Asia/Kolkata"
    default_language: str = "en-IN"


class MembershipSummary(BaseModel):
    organization_id: UUID
    organization_name: str
    role: MemberRoleName


class MyMembership(MembershipSummary):
    # "suspended" while the platform operator has closed the organization.
    organization_status: Literal["active", "suspended"]


class MeOut(BaseModel):
    id: UUID
    email: str
    memberships: list[MyMembership]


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


class AuditPage(BaseModel):
    items: list[AuditEventOut]
    next_after_seq: int | None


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


class CustomRoleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    permissions: list[str] = Field(min_length=1, max_length=100)


class CustomRoleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    permissions: list[str] | None = Field(default=None, min_length=1, max_length=100)
