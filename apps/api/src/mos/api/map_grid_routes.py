"""Map Grid: where the business comes in Google's local results at each point of a grid round
its shop (``map_grid@1``). Reading needs ``knowledge.read``; the setup and starting a check
need ``knowledge.write`` (as for AI search). Numbers are ``MetricValue`` envelopes,
classified ``proxy``: Google's Places API answer stands in for what people see in the Maps
app. A point Google did not answer is failed with the reason, never counted as "not found".
Only place IDs and positions are stored (Google's terms); names are read when asked for."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.connectors import google_places as gp
from mos.core.db import tenant_session
from mos.map_grid import grid, service
from mos.map_grid.models import (
    MAX_KEYWORDS,
    MAX_SPACING_M,
    MIN_SPACING_M,
    POINT_STATUSES,
    MapGridCheck,
    MapGridPoint,
)
from mos.measurement.values import MetricValue

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["map grid"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("knowledge.write"))]
Realm = Literal["live", "demo"]
PointStatus = Literal[POINT_STATUSES]  # type: ignore[valid-type]
ESTIMATE = (
    "Estimate: where Google's Places search put you for this word round each point. The Maps "
    "app also weighs each person's own history and exact location, so people can see a "
    "different order."
)
ATTRIBUTION = "Google Maps"


class MapGridSetupIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    place_id: str | None = Field(None, max_length=300, description="The business's own place.")
    keywords: list[Annotated[str, Field(max_length=80)]] = Field(
        default_factory=list,
        max_length=MAX_KEYWORDS,
        description="Search words customers use, without the business's name.",
    )
    size: Literal[3, 5, 7, 9] = 7
    spacing_m: int = Field(1_000, ge=MIN_SPACING_M, le=MAX_SPACING_M)
    region: str = Field("IN", min_length=2, max_length=2, description="ISO 3166-1 alpha-2.")
    language: str = Field("en", min_length=2, max_length=10)


class MapGridSetupOut(BaseModel):
    place_id: str | None
    keywords: list[str]
    size: int
    spacing_m: int
    region: str
    language: str
    live: bool = Field(description="The platform has a Places API key, so live checks can run.")
    needs: str | None = Field(description="What a live check needs, when it cannot run.")


class MapGridFindIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=2, max_length=200, description="The business's name and town.")
    realm: Realm = "live"


class MapGridCandidateOut(BaseModel):
    place_id: str
    name: str
    address: str


class MapGridFindOut(BaseModel):
    attribution: str = ATTRIBUTION
    stored: bool = Field(False, description="Names and addresses here are never stored.")
    candidates: list[MapGridCandidateOut]


class MapGridCheckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keyword: str = Field(min_length=2, max_length=80)
    realm: Realm = "live"


class MapGridPointOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    row: int
    col: int
    north_m: int = Field(description="Metres north of the business (negative: south).")
    east_m: int = Field(description="Metres east of the business (negative: west).")
    status: PointStatus
    position: int | None = Field(description="1 is first. Null when ranked: not among `seen`.")
    seen: int | None = Field(description="How many places Google listed there.")
    top_place_ids: list[str]
    reason: str | None


class MapGridSummaryOut(BaseModel):
    points: int
    ranked: MetricValue = Field(description="Points Google answered.")
    found: MetricValue = Field(description="Points where the business was in Google's list.")
    top3: MetricValue = Field(description="Points where the business was in the first three.")
    top3_share: MetricValue = Field(description="Percent of the points Google answered.")
    average_position: MetricValue = Field(description="Over the points where it was found.")


class MapGridCheckOut(BaseModel):
    id: UUID
    keyword: str
    checked_on: date
    status: Literal["running", "done"]
    place_id: str
    size: int
    spacing_m: int
    region: str
    language: str
    reason: str | None
    requested_by: UUID
    finished_at: datetime | None
    data_realm: str
    created_at: datetime
    method: str = grid.METHOD
    attribution: str = ATTRIBUTION
    summary: MapGridSummaryOut


class MapGridCheckDetailOut(MapGridCheckOut):
    cells: list[MapGridPointOut] = Field(description="Row by row from the north-west corner.")


class MapGridAheadOut(BaseModel):
    place_id: str
    name: str
    own: bool
    position: int


class MapGridAheadListOut(BaseModel):
    attribution: str = ATTRIBUTION
    stored: bool = Field(False, description="These names are read from Google now, not stored.")
    point_id: UUID
    places: list[MapGridAheadOut]


def _mv(kpi: str, value: str | None, unit: str, realm: str, reason: str, rows: int) -> MetricValue:
    if value is None:
        return MetricValue(
            kpi=kpi,
            version=1,
            status="unavailable",
            value=None,
            unit=unit,
            classification="unavailable",
            reason=reason,
            data_realm=realm,
        )
    return MetricValue(
        kpi=kpi,
        version=1,
        status="ok",
        value=value,
        unit=unit,
        classification="proxy",
        notes=[ESTIMATE],
        rows=rows,
        data_realm=realm,
    )


def summary_out(check: MapGridCheck, rows: list[MapGridPoint]) -> MapGridSummaryOut:
    s = service.summary_of(check, rows)
    realm = check.data_realm
    none = s.ranked == 0
    why = (
        "Google has not answered for any point yet"
        if check.status == "running"
        else (check.reason or "Google answered for no point")
    )
    inputs: dict[str, str | None] = {
        "points": str(s.points),
        "ranked": str(s.ranked),
        "found": str(s.found),
        "top3": str(s.top3),
    }
    out = MapGridSummaryOut(
        points=s.points,
        ranked=_mv(
            "map_grid_ranked", None if none else str(s.ranked), "points", realm, why, s.ranked
        ),
        found=_mv("map_grid_found", None if none else str(s.found), "points", realm, why, s.ranked),
        top3=_mv("map_grid_top3", None if none else str(s.top3), "points", realm, why, s.ranked),
        top3_share=_mv("map_grid_top3_share", s.top3_share, "percent", realm, why, s.ranked),
        average_position=_mv(
            "map_grid_average_position",
            s.average,
            "position",
            realm,
            why if none else "the business was not in Google's list at any point",
            s.found,
        ),
    )
    for v in (out.ranked, out.found, out.top3, out.top3_share, out.average_position):
        v.inputs = inputs
    return out


def check_out(row: MapGridCheck, rows: list[MapGridPoint]) -> dict[str, Any]:
    return {
        "id": row.id,
        "keyword": row.keyword,
        "checked_on": row.checked_on,
        "status": row.status,
        "place_id": row.place_id,
        "size": row.size,
        "spacing_m": row.spacing_m,
        "region": row.region,
        "language": row.language,
        "reason": row.reason,
        "requested_by": row.requested_by,
        "finished_at": row.finished_at,
        "data_realm": row.data_realm,
        "created_at": row.created_at,
        "summary": summary_out(row, rows),
    }


def point_out(check: MapGridCheck, r: MapGridPoint) -> MapGridPointOut:
    north, east = grid.offset_m(grid.Cell(r.row, r.col), check.size, check.spacing_m)
    return MapGridPointOut(
        id=r.id,
        row=r.row,
        col=r.col,
        north_m=int(north),
        east_m=int(east),
        status=r.status,
        position=r.position,
        seen=r.seen,
        top_place_ids=list(r.top_place_ids),
        reason=r.reason,
    )


def _detail(check: MapGridCheck, rows: list[MapGridPoint]) -> dict[str, Any]:
    return {**check_out(check, rows), "cells": [point_out(check, r) for r in rows]}


def _setup_out(s: service.Setup, request: Request) -> MapGridSetupOut:
    live = request.app.state.settings.google_places_api_key is not None
    return MapGridSetupOut(
        place_id=s.place_id,
        keywords=s.keywords,
        size=s.size,
        spacing_m=s.spacing_m,
        region=s.region,
        language=s.language,
        live=live,
        needs=None if live else gp.NEEDS,
    )


async def _places(request: Request, session: Any, brand_id: UUID) -> service.PlacesFor:
    return await service.places_factory(
        session,
        brand_id,
        request.app.state.settings.google_places_api_key,
        request.app.state.places_http,
    )


@router.get("/map-grid/setup", response_model=MapGridSetupOut)
async def get_setup(s: Read, maker: Maker, request: Request) -> Any:
    """The business's place, its search words and the grid's shape."""
    async with tenant_session(s.ctx, maker) as session:
        return _setup_out(await service.setup(session, s.brand_id), request)


@router.put("/map-grid/setup", response_model=MapGridSetupOut)
async def put_setup(body: MapGridSetupIn, s: Write, maker: Maker, request: Request) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return _setup_out(
            await service.set_setup(
                session,
                s.ctx,
                s.brand_id,
                place_id=body.place_id,
                keywords=body.keywords,
                size=body.size,
                spacing_m=body.spacing_m,
                region=body.region,
                language=body.language,
            ),
            request,
        )


@router.post("/map-grid/find", response_model=MapGridFindOut)
async def find_place(body: MapGridFindIn, s: Write, maker: Maker, request: Request) -> Any:
    """Google's matches for the business's name, to pick one. Nothing here is stored."""
    async with tenant_session(s.ctx, maker) as session:
        found = await service.setup(session, s.brand_id)
        places_for = await _places(request, session, s.brand_id)
    candidates = await service.find(
        places_for(body.realm), body.query, found.region, found.language
    )
    return MapGridFindOut(candidates=[MapGridCandidateOut(**c.__dict__) for c in candidates[:10]])


@router.get("/map-grid-checks", response_model=list[MapGridCheckOut])
async def list_checks(
    s: Read,
    maker: Maker,
    realm: Realm | None = None,
    keyword: Annotated[str | None, Query(max_length=80)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> Any:
    """Checks newest first, each with its summary (for the trend over weeks)."""
    async with tenant_session(s.ctx, maker) as session:
        found = await service.checks(session, s.brand_id, realm, keyword, limit)
        rows = await service.points(session, [c.id for c in found])
        return [check_out(c, [r for r in rows if r.check_id == c.id]) for c in found]


@router.post("/map-grid-checks", response_model=MapGridCheckDetailOut, status_code=201)
async def start_check(body: MapGridCheckIn, s: Write, maker: Maker, request: Request) -> Any:
    """Checks one search word over the grid. One a day per word. A live check is
    ``running`` until the worker has ranked each point."""
    async with tenant_session(s.ctx, maker) as session:
        check = await service.start_check(
            session,
            s.ctx,
            s.brand_id,
            keyword=body.keyword,
            realm=body.realm,
            places_for=await _places(request, session, s.brand_id),
        )
        await session.refresh(check)
        return _detail(check, await service.points(session, [check.id]))


@router.get("/map-grid-checks/{check_id}", response_model=MapGridCheckDetailOut)
async def get_check(check_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        check = await service.get_check(session, s.brand_id, check_id)
        return _detail(check, await service.points(session, [check.id]))


@router.get("/map-grid-points/{point_id}/ahead", response_model=MapGridAheadListOut)
async def who_is_ahead(point_id: UUID, s: Read, maker: Maker, request: Request) -> Any:
    """The first three places at one point, by name, read from Google now (Place Details;
    billed per place) and never stored."""
    async with tenant_session(s.ctx, maker) as session:
        places_for = await _places(request, session, s.brand_id)
        row, check = await service.point_of(session, s.brand_id, point_id)
        ids, own, realm, language = (
            list(row.top_place_ids),
            check.place_id,
            row.data_realm,
            check.language,
        )
    ahead = await service.who_is_ahead(places_for(realm), ids, own, language)
    return MapGridAheadListOut(
        point_id=point_id,
        places=[
            MapGridAheadOut(place_id=a.place_id, name=a.name, own=a.own, position=n)
            for n, a in enumerate(ahead, start=1)
        ],
    )
