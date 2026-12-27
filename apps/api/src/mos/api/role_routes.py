"""Custom roles (backlog 9.1.2): ``/orgs/{org}/roles``."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status

from mos.api.deps import Maker, RecentSignIn, require
from mos.api.schemas import (
    BuiltInRoleOut,
    CustomRoleCreate,
    CustomRoleDetail,
    CustomRoleOut,
    CustomRoleUpdate,
    CustomRoleVersionOut,
    RolesOut,
)
from mos.core.db import OrgContext, tenant_session
from mos.iam import roles
from mos.iam import service as iam_service
from mos.iam.models import CustomRole, CustomRoleVersion
from mos.iam.permissions import (
    OWN_ROLE_BASE,
    OWNER_ONLY_PERMISSIONS,
    PERMISSIONS,
    PRIVILEGED_ROLES,
    ROLE_PERMISSIONS,
    privileged,
)
from mos.plans import features

router = APIRouter(prefix="/api/v1/orgs/{org_id}/roles", tags=["members"])

# Asked for when a role with a privileged permission is created or widened.
STEP_UP_ACTION = "custom_role.grant_privileged_permissions"


def _out(
    role: CustomRole, ctx: OrgContext, holders: list[frozenset[UUID] | None] | None = None
) -> CustomRoleOut:
    """``holders``: the brands of the members holding it (``roles.holders_brands``)."""
    gives = roles.held(role)
    return CustomRoleOut(
        id=role.id,
        name=role.name,
        version=role.version,
        permissions=sorted(gives),
        status="archived" if role.status == "archived" else "active",
        privileged=privileged(gives),
        created_at=role.created_at,
        updated_at=role.updated_at,
        editable=role.status == "active"
        and "members.manage" in ctx.permissions
        and gives <= ctx.permissions
        and roles.within_brands(ctx, holders or []),
    )


def _version_out(v: CustomRoleVersion) -> CustomRoleVersionOut:
    return CustomRoleVersionOut.model_validate(
        {
            "version": v.version,
            "change": v.change,
            "name": v.name,
            "permissions": sorted(v.permissions),
            "status": v.status,
            "created_by": v.created_by,
            "created_at": v.created_at,
        }
    )


@router.get("", response_model=RolesOut)
async def list_roles(
    ctx: Annotated[OrgContext, Depends(require("members.read"))], maker: Maker
) -> RolesOut:
    async with tenant_session(ctx, maker) as session:
        custom = await roles.list_roles(session, ctx)
        holders = await roles.holders_brands(session, ctx)
        return RolesOut(
            built_in=[
                BuiltInRoleOut(
                    name=name,
                    permissions=sorted(perms),
                    privileged=name in PRIVILEGED_ROLES,
                )
                for name, perms in ROLE_PERMISSIONS.items()
            ],
            custom=[_out(r, ctx, holders.get(r.id, [])) for r in custom],
            grantable_permissions=sorted(PERMISSIONS - OWNER_ONLY_PERMISSIONS),
            base_permissions=sorted(OWN_ROLE_BASE),
        )


@router.post("", response_model=CustomRoleOut, status_code=status.HTTP_201_CREATED)
async def create_role(
    body: CustomRoleCreate,
    ctx: Annotated[OrgContext, Depends(require("members.manage"))],
    maker: Maker,
    sign_in: RecentSignIn,
) -> CustomRoleOut:
    permissions = frozenset(body.permissions)
    async with tenant_session(ctx, maker) as session:
        await features.require(session, ctx.org_id, "team_tools")
        role = await roles.create_role(session, ctx, name=body.name, permissions=permissions)
        # As for granting a privileged built-in role: asked once the role would be created;
        # raising rolls it back.
        if privileged(permissions):
            sign_in.require(STEP_UP_ACTION)
        return _out(role, ctx)


@router.get("/{role_id}", response_model=CustomRoleDetail)
async def get_role(
    role_id: UUID, ctx: Annotated[OrgContext, Depends(require("members.read"))], maker: Maker
) -> CustomRoleDetail:
    async with tenant_session(ctx, maker) as session:
        role, versions = await roles.get_role(session, ctx, role_id)
        holders = (await roles.holders_brands(session, ctx)).get(role.id, [])
        return CustomRoleDetail(
            **_out(role, ctx, holders).model_dump(), versions=[_version_out(v) for v in versions]
        )


@router.patch("/{role_id}", response_model=CustomRoleOut)
async def update_role(
    role_id: UUID,
    body: CustomRoleUpdate,
    ctx: Annotated[OrgContext, Depends(require("members.manage"))],
    maker: Maker,
    sign_in: RecentSignIn,
) -> CustomRoleOut:
    async with tenant_session(ctx, maker) as session:
        change = await roles.update_role(
            session,
            ctx,
            role_id,
            name=body.name,
            permissions=frozenset(body.permissions) if body.permissions is not None else None,
        )
        # Widening by a privileged permission reaches every member holding the role.
        if privileged(change.added):
            sign_in.require(STEP_UP_ACTION)
        # Holders' open invitations that now give more than the role holds are withdrawn.
        if change.removed:
            await iam_service.revoke_invitations_of_role_holders(
                session, ctx, change.role.id, now=datetime.now(UTC)
            )
        holders = (await roles.holders_brands(session, ctx)).get(change.role.id, [])
        return _out(change.role, ctx, holders)


@router.post("/{role_id}/archive", response_model=CustomRoleOut)
async def archive_role(
    role_id: UUID,
    ctx: Annotated[OrgContext, Depends(require("members.manage"))],
    maker: Maker,
) -> CustomRoleOut:
    async with tenant_session(ctx, maker) as session:
        return _out(await roles.archive_role(session, ctx, role_id), ctx)
