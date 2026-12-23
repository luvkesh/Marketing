"""Custom roles (backlog 9.1.2, SECURITY_AND_GOVERNANCE.md §3).

An organization's own named role is a set of built-in permissions. Deterministic rules,
never a model:

* every permission is a known one, none is owner-only (``OWNER_ONLY_PERMISSIONS``);
* the person saving it holds every permission in it, and every permission it had before,
  so nobody can grant, or take from others, more than they hold themselves;
* each change adds a version (``custom_role_version``) and an audit event;
* members holding the role get its current version's permissions, so narrowing it takes
  effect at their next request.

Creating or widening a role with a privileged permission, and granting such a role, needs
MFA step-up (the routes ask for it, as for granting the built-in privileged roles).
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.iam.models import CustomRole, CustomRoleVersion, Membership
from mos.iam.permissions import OWNER_ONLY_PERMISSIONS, PERMISSIONS


def check_grantable(ctx: OrgContext, permissions: frozenset[str]) -> None:
    """Raises unless ``ctx``'s person may put ``permissions`` in a role."""
    if not permissions:
        raise ProblemError(422, "validation_failed", "a role needs at least one permission")
    unknown = sorted(permissions - PERMISSIONS)
    if unknown:
        raise ProblemError(
            422, "unknown_permission", f"unknown permissions: {', '.join(unknown)}", unknown
        )
    owner_only = sorted(permissions & OWNER_ONLY_PERMISSIONS)
    if owner_only:
        raise ProblemError(
            422,
            "owner_only_permission",
            f"only owners hold these, a custom role cannot: {', '.join(owner_only)}",
            owner_only,
        )
    lacking = sorted(permissions - ctx.permissions)
    if lacking:
        raise ProblemError(
            403,
            "exceeds_own_permissions",
            f"you cannot grant permissions you do not hold: {', '.join(lacking)}",
            lacking,
        )


def _clean_name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not cleaned:
        raise ProblemError(422, "validation_failed", "a role needs a name")
    return cleaned


async def _name_taken(
    session: AsyncSession, ctx: OrgContext, name: str, except_id: UUID | None
) -> bool:
    query = select(CustomRole.id).where(
        CustomRole.organization_id == ctx.org_id,
        CustomRole.status == "active",
        func.lower(CustomRole.name) == name.lower(),
    )
    if except_id is not None:
        query = query.where(CustomRole.id != except_id)
    return await session.scalar(query) is not None


def _person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "forbidden", "only people can manage roles")
    return ctx.user_id


async def _record_version(
    session: AsyncSession, ctx: OrgContext, role: CustomRole, change: str
) -> None:
    session.add(
        CustomRoleVersion(
            organization_id=ctx.org_id,
            role_id=role.id,
            version=role.version,
            change=change,
            name=role.name,
            permissions=list(role.permissions),
            status=role.status,
            created_by=_person(ctx),
        )
    )
    await session.flush()


async def create_role(
    session: AsyncSession, ctx: OrgContext, *, name: str, permissions: frozenset[str]
) -> CustomRole:
    person = _person(ctx)
    cleaned = _clean_name(name)
    check_grantable(ctx, permissions)
    if await _name_taken(session, ctx, cleaned, None):
        raise ProblemError(409, "role_name_taken", "a role with this name already exists")
    role = CustomRole(
        organization_id=ctx.org_id,
        name=cleaned,
        version=1,
        permissions=sorted(permissions),
        status="active",
        created_by=person,
        updated_by=person,
    )
    session.add(role)
    await session.flush()
    await session.refresh(role)
    await _record_version(session, ctx, role, "created")
    await audit.record(
        session,
        ctx,
        "custom_role.created",
        "custom_role",
        role.id,
        {"name": role.name, "version": 1, "permissions": role.permissions},
    )
    return role


@dataclass(frozen=True)
class RoleChange:
    role: CustomRole
    added: frozenset[str]
    removed: frozenset[str]


async def _locked(session: AsyncSession, ctx: OrgContext, role_id: UUID) -> CustomRole:
    role = await session.get(CustomRole, role_id, with_for_update=True)
    if role is None or role.organization_id != ctx.org_id:
        raise not_found("role")
    return role


def _check_holds_current(ctx: OrgContext, role: CustomRole) -> None:
    lacking = sorted(frozenset(role.permissions) - ctx.permissions)
    if lacking:
        raise ProblemError(
            403,
            "exceeds_own_permissions",
            f"this role holds permissions you do not: {', '.join(lacking)}",
            lacking,
        )


async def update_role(
    session: AsyncSession,
    ctx: OrgContext,
    role_id: UUID,
    *,
    name: str | None,
    permissions: frozenset[str] | None,
) -> RoleChange:
    """A new version when the name or the permissions change; nothing when neither does."""
    _person(ctx)
    role = await _locked(session, ctx, role_id)
    if role.status != "active":
        raise ProblemError(409, "role_archived", "this role is archived")
    _check_holds_current(ctx, role)
    before = frozenset(role.permissions)
    after = before if permissions is None else permissions
    check_grantable(ctx, after)
    new_name = role.name if name is None else _clean_name(name)
    if new_name == role.name and after == before:
        return RoleChange(role, frozenset(), frozenset())
    if new_name.lower() != role.name.lower() and await _name_taken(session, ctx, new_name, role.id):
        raise ProblemError(409, "role_name_taken", "a role with this name already exists")
    old_name, old_version = role.name, role.version
    role.name, role.permissions = new_name, sorted(after)
    role.version += 1
    role.updated_by = _person(ctx)
    await session.flush()
    await session.refresh(role)
    await _record_version(session, ctx, role, "updated")
    added, removed = after - before, before - after
    await audit.record(
        session,
        ctx,
        "custom_role.updated",
        "custom_role",
        role.id,
        {
            "before": {"name": old_name, "version": old_version, "permissions": sorted(before)},
            "after": {"name": role.name, "version": role.version, "permissions": role.permissions},
            "added": sorted(added),
            "removed": sorted(removed),
        },
    )
    return RoleChange(role, added, removed)


async def archive_role(session: AsyncSession, ctx: OrgContext, role_id: UUID) -> CustomRole:
    """Refused while a member (active or invited) still holds the role."""
    _person(ctx)
    role = await _locked(session, ctx, role_id)
    if role.status == "archived":
        return role
    _check_holds_current(ctx, role)
    held = await session.scalar(
        select(func.count())
        .select_from(Membership)
        .where(
            Membership.organization_id == ctx.org_id,
            Membership.custom_role_id == role.id,
            Membership.status != "revoked",
        )
    )
    if held:
        raise ProblemError(
            409, "role_in_use", "give the members holding this role another role first"
        )
    role.status = "archived"
    role.version += 1
    role.updated_by = _person(ctx)
    await session.flush()
    await session.refresh(role)
    await _record_version(session, ctx, role, "archived")
    await audit.record(
        session,
        ctx,
        "custom_role.archived",
        "custom_role",
        role.id,
        {"version": role.version, "name": role.name},
    )
    return role


async def list_roles(session: AsyncSession, ctx: OrgContext) -> list[CustomRole]:
    return list(
        await session.scalars(
            select(CustomRole)
            .where(CustomRole.organization_id == ctx.org_id)
            .order_by(CustomRole.status, func.lower(CustomRole.name), CustomRole.id)
        )
    )


async def get_role(
    session: AsyncSession, ctx: OrgContext, role_id: UUID
) -> tuple[CustomRole, list[CustomRoleVersion]]:
    role = await session.get(CustomRole, role_id)
    if role is None or role.organization_id != ctx.org_id:
        raise not_found("role")
    versions = list(
        await session.scalars(
            select(CustomRoleVersion)
            .where(
                CustomRoleVersion.organization_id == ctx.org_id,
                CustomRoleVersion.role_id == role.id,
            )
            .order_by(CustomRoleVersion.version)
        )
    )
    return role, versions


async def active_role(session: AsyncSession, org_id: UUID, role_id: UUID) -> CustomRole | None:
    """The organization's active role, or None (unknown, another organization's, archived)."""
    role = await session.get(CustomRole, role_id)
    if role is None or role.organization_id != org_id or role.status != "active":
        return None
    return role


async def permissions_of(session: AsyncSession, org_id: UUID, role_id: UUID) -> frozenset[str]:
    """A custom-role member's permissions: the role's current version, limited again to the
    known, non-owner-only permissions. An archived or missing role gives none."""
    role = await active_role(session, org_id, role_id)
    if role is None:
        return frozenset()
    return frozenset(role.permissions) & (PERMISSIONS - OWNER_ONLY_PERMISSIONS)
