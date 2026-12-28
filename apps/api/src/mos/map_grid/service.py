"""Map Grid: where the business comes in Google's local results, point by point round its
shop (docs/ENGINEERING_BACKLOG.md "Map Grid").

A person picks their business once (Google's "find" search; only the place ID is kept) and
lists up to five search words customers use ("travel agent"). A check takes one word and,
at each point of the grid, asks Google's Places Text Search for it with the search leaning
to that point, and notes where the business's place ID comes in the list. Demo checks use
the twin and finish at once; a live check needs the platform's Places API key and is run by
the connector worker (``MapGridCheck``), point by point.

The positions are the API's answer, not what each person sees in the Maps app (which tailors
results to the person), so every number is an estimate (``proxy``). A point that could not be
asked is failed with the reason, never "not found" (missing is not zero).

Checking changes nothing outside, so it is not an Action Gateway action. Every write is
audited. What may be stored is set by Google's terms (connectors/google_places/README.md).
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

import httpx
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.connectors import google_places as gp
from mos.core.countries import is_country
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.timezones import known_zone
from mos.map_grid import grid
from mos.map_grid.models import (
    MAX_KEYWORDS,
    MAX_SPACING_M,
    MIN_SPACING_M,
    SIZES,
    TOP,
    MapGridCheck,
    MapGridPoint,
    MapGridSetup,
)
from mos.outbox import service as outbox
from mos.tenancy.models import Brand

CHECK_REQUESTED = "map_grid.check_requested"
DEFAULTS = {"size": 7, "spacing_m": 1_000, "region": "IN", "language": "en"}
LANGUAGE = r"^[a-z]{2,3}(-[A-Z]{2})?$"
PlacesFor = Callable[[str], gp.Places | None]


def _person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person sets up and starts Map Grid")
    return ctx.user_id


@dataclass(frozen=True)
class Setup:
    place_id: str | None
    keywords: list[str]
    size: int
    spacing_m: int
    region: str
    language: str


async def setup(session: AsyncSession, brand_id: UUID) -> Setup:
    row = await session.scalar(select(MapGridSetup).where(MapGridSetup.brand_id == brand_id))
    if row is None:
        return Setup(None, [], **DEFAULTS)  # type: ignore[arg-type]
    return Setup(
        row.place_id, list(row.keywords), row.size, row.spacing_m, row.region, row.language
    )


def _keywords(values: list[str]) -> list[str]:
    seen: dict[str, str] = {}
    for v in values:
        v = " ".join(v.split())
        if v:
            seen.setdefault(grid.fold(v), v)
    out = list(seen.values())
    if len(out) > MAX_KEYWORDS or any(not 2 <= len(k) <= 80 for k in out):
        raise ProblemError(
            422, "validation_failed", f"at most {MAX_KEYWORDS} search words of 2 to 80 characters"
        )
    return out


async def set_setup(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    place_id: str | None,
    keywords: list[str],
    size: int,
    spacing_m: int,
    region: str,
    language: str,
) -> Setup:
    user = _person(ctx)
    if place_id is not None and not re.fullmatch(gp.PLACE_ID, place_id):
        raise ProblemError(422, "validation_failed", "that is not a Google place ID")
    if size not in SIZES:
        raise ProblemError(
            422, "validation_failed", f"a grid is {', '.join(map(str, SIZES))} points a side"
        )
    if not MIN_SPACING_M <= spacing_m <= MAX_SPACING_M:
        raise ProblemError(
            422, "validation_failed", f"points are {MIN_SPACING_M} to {MAX_SPACING_M} metres apart"
        )
    region = region.strip().upper()
    if not is_country(region):
        raise ProblemError(
            422, "validation_failed", "that is not a country: choose one from the list"
        )
    if not re.fullmatch(LANGUAGE, language):
        raise ProblemError(422, "validation_failed", "a language looks like en or hi")
    words = _keywords(keywords)
    row = await session.scalar(
        select(MapGridSetup).where(MapGridSetup.brand_id == brand_id).with_for_update()
    )
    before = (
        {
            "place_id": row.place_id,
            "keywords": list(row.keywords),
            "size": row.size,
            "spacing_m": row.spacing_m,
            "region": row.region,
            "language": row.language,
        }
        if row
        else None
    )
    if row is None:
        row = MapGridSetup(id=uuid7(), organization_id=ctx.org_id, brand_id=brand_id)
        session.add(row)
    row.place_id, row.keywords, row.size, row.spacing_m = place_id, words, size, spacing_m
    row.region, row.language, row.updated_by = region, language, user
    await session.flush()
    after = {
        "place_id": place_id,
        "keywords": words,
        "size": size,
        "spacing_m": spacing_m,
        "region": region,
        "language": language,
    }
    if before != after:
        await audit.record(
            session,
            ctx,
            "map_grid.setup.changed",
            "map_grid_setup",
            row.id,
            {"before": before, "after": after},
        )
    return await setup(session, brand_id)


async def find(
    places: gp.Places | None, query: str, region: str, language: str
) -> list[gp.Candidate]:
    """Google's matches for the business, to pick one; nothing is stored."""
    query = " ".join(query.split())
    if not 2 <= len(query) <= 200:
        raise ProblemError(422, "validation_failed", "type 2 to 200 characters")
    if places is None:
        raise ProblemError(409, "no_places_key", f"Map Grid needs {gp.NEEDS}")
    try:
        return await places.find(query, region, language)
    except gp.PlacesError as err:
        raise ProblemError(502, "places_failed", f"Google did not answer: {err.code}") from None


# --- checks ----------------------------------------------------------------------------


async def brand_today(session: AsyncSession, brand_id: UUID, now: datetime | None = None) -> date:
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    return (now or datetime.now(UTC)).astimezone(known_zone(brand.timezone)).date()


async def _brand_name(session: AsyncSession, brand_id: UUID) -> str:
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    return brand.name


@dataclass(frozen=True)
class Read:
    status: str
    position: int | None = None
    seen: int | None = None
    top: tuple[str, ...] = ()
    reason: str | None = None


async def read_point(
    places: gp.Places, check: MapGridCheck, centre: gp.Point, cell: grid.Cell
) -> Read:
    """Asks Google for the check's word round one point. Raises ``PlacesError`` when Google
    did not answer (the caller decides whether to try again)."""
    lat, lng = grid.at(centre.latitude, centre.longitude, cell, check.size, check.spacing_m)
    ids = await places.ranking(
        check.keyword,
        gp.Point(lat, lng),
        grid.radius_m(check.spacing_m),
        check.region,
        check.language,
        check.place_id,
    )
    position = ids.index(check.place_id) + 1 if check.place_id in ids else None
    return Read("ranked", position, len(ids), tuple(ids[:TOP]))


def _store(row: MapGridPoint, read: Read) -> None:
    row.status = read.status
    row.position, row.seen = read.position, read.seen
    row.top_place_ids, row.reason = list(read.top), read.reason
    row.ranked_at = datetime.now(UTC) if read.status == "ranked" else None


async def start_check(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    keyword: str,
    realm: str,
    places_for: PlacesFor,
) -> MapGridCheck:
    """Checks one search word over the grid. One a day per word and realm. Demo checks are
    answered by the twin at once; a live check waits for the connector worker."""
    user = _person(ctx)
    found = await setup(session, brand_id)
    if found.place_id is None and realm == "live":
        raise ProblemError(409, "no_place", "pick your business on Google first")
    key = grid.fold(keyword)
    word = next((k for k in found.keywords if grid.fold(k) == key), None)
    if word is None:
        raise ProblemError(422, "unknown_keyword", "add the search word to your list first")
    places = places_for(realm)
    if places is None:
        raise ProblemError(409, "no_places_key", f"Map Grid needs {gp.NEEDS}")
    check = MapGridCheck(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        keyword=word,
        keyword_key=key,
        checked_on=await brand_today(session, brand_id),
        status="running",
        place_id=found.place_id or gp.DEMO_SELF,
        size=found.size,
        spacing_m=found.spacing_m,
        region=found.region,
        language=found.language,
        requested_by=user,
        data_realm=realm,
    )
    try:
        async with session.begin_nested():
            session.add(check)
            await session.flush()
    except IntegrityError:
        raise ProblemError(
            409, "checked_today", "this word was checked today already; the next check is tomorrow"
        ) from None
    rows = [
        MapGridPoint(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=brand_id,
            check_id=check.id,
            row=c.row,
            col=c.col,
            status="waiting",
            top_place_ids=[],
            data_realm=realm,
        )
        for c in grid.cells(check.size)
    ]
    session.add_all(rows)
    if places.simulated:
        centre = await places.centre(check.place_id)
        for r in rows:
            _store(r, await read_point(places, check, centre, grid.Cell(r.row, r.col)))
        check.status, check.finished_at = "done", datetime.now(UTC)
    await session.flush()
    if not places.simulated:
        await outbox.emit(
            session,
            ctx,
            CHECK_REQUESTED,
            "map_grid_check",
            check.id,
            {"realm": realm, "points": len(rows)},
            brand_id=brand_id,
        )
    await audit.record(
        session,
        ctx,
        "map_grid.check.started",
        "map_grid_check",
        check.id,
        {
            "realm": realm,
            "keyword": word,
            "size": check.size,
            "spacing_m": check.spacing_m,
            "status": check.status,
        },
    )
    return check


# --- the connector worker's part (live checks) -------------------------------------------


async def run(
    maker: async_sessionmaker[AsyncSession],
    org_id: UUID,
    check_id: UUID,
    places: gp.Places | None,
    *,
    last_try: bool = True,
) -> int:
    """Ranks every waiting point of a live check, storing each as it comes, with no
    transaction open while Google is asked. The centre is read again on every run and
    never stored. Returns how many points are still waiting: more than none only when
    Google was busy and this was not the last try (the caller runs it again; ranked
    points are kept). A refused key, or the last try, fails what is left with the reason."""
    ctx = OrgContext(org_id, "system", None)
    async with tenant_session(ctx, maker) as session:
        check = await session.get(MapGridCheck, check_id)
        if check is None or check.status == "done":
            return 0
        session.expunge(check)
        waiting = list(
            await session.execute(
                select(MapGridPoint.id, MapGridPoint.row, MapGridPoint.col)
                .where(MapGridPoint.check_id == check_id, MapGridPoint.status == "waiting")
                .order_by(MapGridPoint.row, MapGridPoint.col)
            )
        )
    stop: str | None = None
    centre: gp.Point | None = None
    left = len(waiting)
    if places is None:
        stop = f"needs_key: {gp.NEEDS}"
    else:
        try:
            centre = await places.centre(check.place_id)
        except gp.PlacesError as err:
            if err.retry and not last_try:
                return left
            stop = f"{err.code}: {err.detail}"
    for point_id, r, c in waiting:
        if stop is None and places is not None and centre is not None:
            try:
                read = await read_point(places, check, centre, grid.Cell(r, c))
            except gp.PlacesError as err:
                if err.retry and not last_try:
                    return left
                stop = f"{err.code}: {err.detail}"
        if stop is not None:
            read = Read("failed", reason=stop[:300])
        async with tenant_session(ctx, maker) as session:
            row = await session.get(MapGridPoint, point_id, with_for_update=True)
            if row is not None and row.status == "waiting":
                _store(row, read)
                await session.flush()
        left -= 1
    return 0


async def finish(maker: async_sessionmaker[AsyncSession], org_id: UUID, check_id: UUID) -> None:
    """Closes a check: a point still waiting was not asked (never "not found")."""
    ctx = OrgContext(org_id, "system", None)
    async with tenant_session(ctx, maker) as session:
        check = await session.get(MapGridCheck, check_id, with_for_update=True)
        if check is None or check.status == "done":
            return
        rows = await points(session, [check_id])
        for row in rows:
            if row.status == "waiting":
                _store(row, Read("failed", reason="not_asked: the check ended before this point"))
        failed = [r.reason for r in rows if r.status == "failed"]
        if failed and len(failed) == len(rows):
            check.reason = (failed[0] or "")[:300]
        check.status, check.finished_at = "done", datetime.now(UTC)
        await session.flush()
        await audit.record(
            session,
            ctx,
            "map_grid.check.finished",
            "map_grid_check",
            check.id,
            {
                "realm": check.data_realm,
                "ranked": sum(1 for r in rows if r.status == "ranked"),
                "failed": len(failed),
            },
        )


async def get_check(session: AsyncSession, brand_id: UUID, check_id: UUID) -> MapGridCheck:
    row = await session.get(MapGridCheck, check_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("check")
    return row


async def checks(
    session: AsyncSession,
    brand_id: UUID,
    realm: str | None = None,
    keyword: str | None = None,
    limit: int = 30,
) -> list[MapGridCheck]:
    q = select(MapGridCheck).where(MapGridCheck.brand_id == brand_id)
    if realm is not None:
        q = q.where(MapGridCheck.data_realm == realm)
    if keyword is not None:
        q = q.where(MapGridCheck.keyword_key == grid.fold(keyword))
    return list(
        await session.scalars(
            q.order_by(MapGridCheck.checked_on.desc(), MapGridCheck.id.desc()).limit(limit)
        )
    )


async def points(session: AsyncSession, check_ids: list[UUID]) -> list[MapGridPoint]:
    if not check_ids:
        return []
    return list(
        await session.scalars(
            select(MapGridPoint)
            .where(MapGridPoint.check_id.in_(check_ids))
            .order_by(MapGridPoint.check_id, MapGridPoint.row, MapGridPoint.col)
        )
    )


def summary_of(check: MapGridCheck, rows: list[MapGridPoint]) -> grid.Summary:
    return grid.summary(
        check.size * check.size,
        [grid.Reading(r.position, r.seen or 0) for r in rows if r.status == "ranked"],
    )


@dataclass(frozen=True)
class Ahead:
    place_id: str
    name: str
    own: bool


async def point_of(
    session: AsyncSession, brand_id: UUID, point_id: UUID
) -> tuple[MapGridPoint, MapGridCheck]:
    row = await session.get(MapGridPoint, point_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("point")
    check = await session.get(MapGridCheck, row.check_id)
    if check is None:
        raise not_found("point")
    return row, check


async def who_is_ahead(
    places: gp.Places | None, place_ids: list[str], own: str, language: str
) -> list[Ahead]:
    """The names of the first places at one point, read from Google now and not stored.
    Called with no transaction open."""
    if not place_ids:
        return []
    if places is None:
        raise ProblemError(409, "no_places_key", f"Map Grid needs {gp.NEEDS}")
    try:
        names = await places.names(place_ids, language)
    except gp.PlacesError as err:
        raise ProblemError(502, "places_failed", f"Google did not answer: {err.code}") from None
    return [Ahead(pid, names.get(pid, ""), pid == own) for pid in place_ids]


def places_for_brand(
    brand_name: str, key: SecretStr | None, http: httpx.AsyncClient | None
) -> PlacesFor:
    return lambda realm: gp.places_for(realm, key, http, brand_name)


async def places_factory(
    session: AsyncSession,
    brand_id: UUID,
    key: SecretStr | None,
    http: httpx.AsyncClient | None,
) -> PlacesFor:
    return places_for_brand(await _brand_name(session, brand_id), key, http)
