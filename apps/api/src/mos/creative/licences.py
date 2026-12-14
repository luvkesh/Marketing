"""Asset licences (backlog 4.3.1): the terms each asset is used under.

A licence is never edited: recording one makes it the asset's current licence and keeps
the earlier ones as history. An asset's licence is ``valid``, ``expiring`` (its last day is
within ``EXPIRING_DAYS``), ``expired``, ``not_started`` or ``missing``, counted in the
brand's time zone. QA fails a channel adaptation showing an asset whose licence is missing,
expired or not started on the day it goes out (check ``licences_valid``, backlog 4.4.1).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Final, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Select, and_, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative.models import AssetLicense, AssetVersion, CreativeAsset
from mos.tenancy.models import Brand

EXPIRING_DAYS: Final = 30
LicenceState = Literal["valid", "expiring", "expired", "not_started", "missing"]
LICENCE_STATES: Final = ("valid", "expiring", "expired", "not_started", "missing")


@dataclass(frozen=True)
class Terms:
    basis: str
    licensor: str | None = None
    terms: str | None = None
    scope: str | None = None
    source_url: str | None = None
    reference: str | None = None
    starts_on: date | None = None
    expires_on: date | None = None


async def today(session: AsyncSession, brand_id: UUID) -> date:
    """Today in the brand's time zone."""
    brand = await session.get(Brand, brand_id)
    try:
        zone = ZoneInfo(brand.timezone if brand else "UTC")
    except ZoneInfoNotFoundError:
        zone = ZoneInfo("UTC")
    return datetime.now(UTC).astimezone(zone).date()


def state(licence: AssetLicense | None, on: date) -> LicenceState:
    if licence is None:
        return "missing"
    if licence.expires_on is not None and licence.expires_on < on:
        return "expired"
    if licence.starts_on is not None and licence.starts_on > on:
        return "not_started"
    if licence.expires_on is not None and licence.expires_on <= on + timedelta(EXPIRING_DAYS):
        return "expiring"
    return "valid"


def _line(value: str | None) -> str | None:
    """One line, single spaced; empty means not given."""
    return " ".join(value.split()) or None if value is not None else None


def _text(value: str | None) -> str | None:
    return value.strip() or None if value is not None else None


def current_subquery() -> Select[AssetLicense]:
    return (
        select(AssetLicense)
        .ext(distinct_on(AssetLicense.asset_id))
        .order_by(AssetLicense.asset_id, AssetLicense.created_at.desc(), AssetLicense.id.desc())
    )


async def current(session: AsyncSession, asset_ids: list[UUID]) -> dict[UUID, AssetLicense]:
    """Each asset's current licence (the newest recorded)."""
    if not asset_ids:
        return {}
    rows = await session.scalars(current_subquery().where(AssetLicense.asset_id.in_(asset_ids)))
    return {r.asset_id: r for r in rows}


def where_state(
    query: Select[CreativeAsset], wanted: LicenceState, on: date
) -> Select[CreativeAsset]:
    """Narrows an asset query to assets whose current licence is in ``wanted``."""
    cur = current_subquery().subquery()
    query = query.outerjoin(cur, cur.c.asset_id == CreativeAsset.id)
    soon = on + timedelta(EXPIRING_DAYS)
    started = or_(cur.c.starts_on.is_(None), cur.c.starts_on <= on)
    if wanted == "missing":
        return query.where(cur.c.id.is_(None))
    if wanted == "expired":
        return query.where(cur.c.expires_on < on)
    if wanted == "not_started":
        # A licence ends on or after it starts, so one not started has not expired.
        return query.where(cur.c.starts_on > on)
    if wanted == "expiring":
        return query.where(started, and_(cur.c.expires_on >= on, cur.c.expires_on <= soon))
    return query.where(
        cur.c.id.is_not(None), started, or_(cur.c.expires_on.is_(None), cur.c.expires_on > soon)
    )


@dataclass(frozen=True)
class Shown:
    """The licence state of the asset shown at ``position`` of an adaptation."""

    position: int
    state: LicenceState
    starts_on: date | None
    expires_on: date | None


async def shown(
    session: AsyncSession, brand_id: UUID, asset_version_ids: Sequence[UUID], on: date
) -> list[Shown]:
    """Each shown version's asset licence state on ``on``, in order; versions that are not
    the brand's are left out (the assets check reports them)."""
    if not asset_version_ids:
        return []
    rows = await session.execute(
        select(AssetVersion.id, AssetVersion.asset_id).where(
            AssetVersion.id.in_(list(asset_version_ids)), AssetVersion.brand_id == brand_id
        )
    )
    asset_of = {version_id: asset_id for version_id, asset_id in rows}
    licences = await current(session, list(set(asset_of.values())))
    out: list[Shown] = []
    for i, version_id in enumerate(asset_version_ids):
        if version_id not in asset_of:
            continue
        licence = licences.get(asset_of[version_id])
        out.append(
            Shown(
                i,
                state(licence, on),
                licence.starts_on if licence else None,
                licence.expires_on if licence else None,
            )
        )
    return out


async def history(session: AsyncSession, asset_id: UUID) -> list[AssetLicense]:
    """Newest first."""
    rows = await session.scalars(
        select(AssetLicense)
        .where(AssetLicense.asset_id == asset_id)
        .order_by(AssetLicense.created_at.desc(), AssetLicense.id.desc())
    )
    return list(rows)


async def record(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, asset_id: UUID, terms: Terms
) -> AssetLicense:
    """Makes ``terms`` the asset's current licence."""
    asset = await session.get(CreativeAsset, asset_id)
    if asset is None or asset.brand_id != brand_id:
        raise not_found("asset")
    licensor, text_terms = _line(terms.licensor), _text(terms.terms)
    if terms.basis in {"licensed", "generated"} and licensor is None:
        raise ProblemError(422, "licensor_required", "name who licenses the asset")
    if terms.basis == "licensed" and text_terms is None:
        raise ProblemError(422, "terms_required", "write the licence's terms")
    if terms.starts_on and terms.expires_on and terms.expires_on < terms.starts_on:
        raise ProblemError(422, "dates_out_of_order", "the licence ends before it starts")
    row = AssetLicense(
        organization_id=ctx.org_id,
        brand_id=asset.brand_id,
        asset_id=asset.id,
        basis=terms.basis,
        licensor=licensor,
        terms=text_terms,
        scope=_text(terms.scope),
        source_url=_line(terms.source_url),
        reference=_line(terms.reference),
        starts_on=terms.starts_on,
        expires_on=terms.expires_on,
        created_by_type=ctx.actor_type,
        created_by_id=ctx.actor_id,
        created_at=datetime.now(UTC),
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "asset_license.recorded",
        "asset_license",
        row.id,
        {
            "brand_id": str(asset.brand_id),
            "asset_id": str(asset.id),
            "basis": row.basis,
            "licensor": row.licensor,
            "expires_on": row.expires_on.isoformat() if row.expires_on else None,
        },
    )
    return row
