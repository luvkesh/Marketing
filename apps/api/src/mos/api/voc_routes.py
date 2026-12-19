"""Voice of customer (growth backlog G.8.1): the brand's themes, and what customers wrote
counted by theme in code (``voc@1``). Reading needs ``knowledge.read``; editing themes
``knowledge.write``. Counts are ``MetricValue`` envelopes: a period with no messages is
unavailable, never zero."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.measurement.values import MetricValue
from mos.voc import service
from mos.voc import themes as voc
from mos.voc.models import MAX_TERM, MAX_TERMS, VocTheme

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["voice of customer"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("knowledge.write"))]
Realm = Literal["live", "demo"]
Days = Annotated[int, Query(ge=1, le=service.MAX_DAYS)]
Source = Literal["comment", "whatsapp", "review"]


class VocThemeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=60)
    terms: list[Annotated[str, Field(max_length=MAX_TERM)]] = Field(
        min_length=1,
        max_length=MAX_TERMS,
        description="Words or phrases; a message matches when one appears as whole words.",
    )


class VocThemeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    terms: list[str]
    created_by: UUID
    created_at: datetime


class VocThemeCountOut(BaseModel):
    key: str = Field(description="The theme's id, or flag:complaint / flag:urgent.")
    name: str
    terms: list[str]
    count: MetricValue
    share: MetricValue = Field(description="Percent of every message in the period.")
    previous: MetricValue = Field(description="The same count in the period just before.")
    change: MetricValue = Field(description="Percent change against the period before.")
    by_source: dict[Source, int]


class VoiceOut(BaseModel):
    method: str = voc.METHOD
    period_start: datetime
    period_end: datetime
    data_realm: Realm
    messages: MetricValue
    by_source: dict[Source, int]
    themes: list[VocThemeCountOut]


class VoiceMessageOut(BaseModel):
    source: Source
    id: UUID
    channel: str
    text: str
    at: datetime


def _mv(kpi: str, value: Any, unit: str, realm: str, reason: str, notes: list[str]) -> MetricValue:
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
        value=str(value),
        unit=unit,
        classification="measured" if unit == "messages" else "calculated",
        notes=notes,
        data_realm=realm,
    )


def voice_out(result: voc.Result, start: datetime, end: datetime, realm: Realm) -> VoiceOut:
    none = result.total == 0
    themes = []
    for c in result.counts:
        themes.append(
            VocThemeCountOut(
                key=c.theme.key,
                name=c.theme.name,
                terms=list(c.theme.terms),
                count=_mv(
                    "voc_theme_count",
                    None if none else c.count,
                    "messages",
                    realm,
                    voc.NO_MESSAGES,
                    [f"Messages matching the theme ({voc.METHOD})"],
                ),
                share=_mv(
                    "voc_theme_share",
                    voc.share(c.count, result.total),
                    "percent",
                    realm,
                    voc.NO_MESSAGES,
                    [f"{c.count} of {result.total} messages"],
                ),
                previous=_mv(
                    "voc_theme_count",
                    None if result.previous_total == 0 else c.previous,
                    "messages",
                    realm,
                    "no customer messages in the period before",
                    ["The period of equal length just before"],
                ),
                change=_mv(
                    "voc_theme_change",
                    None if none else voc.change(c.count, c.previous),
                    "percent",
                    realm,
                    voc.NO_MESSAGES if none else voc.NONE_BEFORE,
                    [f"{c.previous} before, {c.count} now"],
                ),
                by_source=c.by_source,
            )
        )
    return VoiceOut(
        period_start=start,
        period_end=end,
        data_realm=realm,
        messages=_mv(
            "voc_messages",
            None if none else result.total,
            "messages",
            realm,
            voc.NO_MESSAGES,
            ["Comments, WhatsApp messages and reviews; spam left out"],
        ),
        by_source=result.by_source,
        themes=themes,
    )


def voc_theme_out(row: VocTheme) -> VocThemeOut:
    return VocThemeOut.model_validate(row)


@router.get("/voc-themes", response_model=list[VocThemeOut])
async def list_themes(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return [voc_theme_out(r) for r in await service.listed(session, s.brand_id)]


@router.post("/voc-themes", response_model=VocThemeOut, status_code=201)
async def add_theme(s: Write, maker: Maker, body: VocThemeIn) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return voc_theme_out(await service.add(session, s.ctx, s.brand_id, body.name, body.terms))


@router.get("/voc-themes/{theme_id}", response_model=VocThemeOut)
async def get_theme(s: Read, maker: Maker, theme_id: UUID) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return voc_theme_out(await service.get(session, s.brand_id, theme_id))


@router.put("/voc-themes/{theme_id}", response_model=VocThemeOut)
async def change_theme(s: Write, maker: Maker, theme_id: UUID, body: VocThemeIn) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await service.change(session, s.ctx, s.brand_id, theme_id, body.name, body.terms)
        return voc_theme_out(row)


@router.delete("/voc-themes/{theme_id}", status_code=204)
async def archive_theme(s: Write, maker: Maker, theme_id: UUID) -> Response:
    async with tenant_session(s.ctx, maker) as session:
        await service.archive(session, s.ctx, s.brand_id, theme_id, datetime.now(UTC))
    return Response(status_code=204)


@router.get("/voice-of-customer", response_model=VoiceOut)
async def voice_of_customer(s: Read, maker: Maker, days: Days = 30, realm: Realm = "live") -> Any:
    """What customers wrote in the last ``days`` days, counted by theme (``voc@1``)."""
    end = datetime.now(UTC)
    async with tenant_session(s.ctx, maker) as session:
        result = await service.counted(session, s.brand_id, realm, end, days)
    return voice_out(result, end - timedelta(days=days), end, realm)


@router.get("/voice-of-customer/messages", response_model=list[VoiceMessageOut])
async def voice_messages(
    s: Read,
    maker: Maker,
    theme: Annotated[str, Query(min_length=1, max_length=40)],
    days: Days = 30,
    realm: Realm = "live",
) -> Any:
    """The messages one theme counted, newest first (at most 50)."""
    async with tenant_session(s.ctx, maker) as session:
        found = await service.theme_messages(
            session, s.brand_id, realm, theme, datetime.now(UTC), days
        )
    return [
        VoiceMessageOut(source=m.source, id=m.ref, channel=m.channel, text=m.text, at=m.at)
        for m in found
    ]
