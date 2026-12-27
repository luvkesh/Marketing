"""AI search visibility: the questions customers ask AI assistants, each check, and whether
the answers named the business (found in code, ``ai_search@2``). Reading needs
``knowledge.read``; choosing questions and names and starting a check need
``knowledge.write`` (as for research pages). Counts are ``MetricValue`` envelopes over
sampled answers: an assistant that gave no answer is unavailable, never zero."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from mos.ai_search import advice as advising
from mos.ai_search import detect, service
from mos.ai_search.models import (
    ANSWER_STATUSES,
    MAX_DOMAINS,
    MAX_NAMES,
    PROVIDER_KEYS,
    QUESTION_STATUSES,
    AiSearchAnswer,
    AiSearchCheck,
)
from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.measurement.values import MetricValue

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["ai search"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("knowledge.write"))]
Realm = Literal["live", "demo"]
ProviderKey = Literal[PROVIDER_KEYS]  # type: ignore[valid-type]
QuestionStatus = Literal[QUESTION_STATUSES]  # type: ignore[valid-type]
AnswerStatus = Literal[ANSWER_STATUSES]  # type: ignore[valid-type]
SAMPLED = (
    "Sampled: counts answers this check got from the assistant's API. Assistants answer the "
    "same question differently each time, and their apps can differ from their APIs."
)


class AiSearchProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    names: list[Annotated[str, Field(max_length=120)]] = Field(
        default_factory=list,
        max_length=MAX_NAMES,
        description="Other spellings of the business's name to count, besides the brand's name.",
    )
    domains: list[Annotated[str, Field(max_length=253)]] = Field(
        default_factory=list,
        max_length=MAX_DOMAINS,
        description="The business's own domains, besides its active sites'.",
    )
    country: str = Field("IN", min_length=2, max_length=2, description="ISO 3166-1 alpha-2.")


class AiSearchProfileOut(BaseModel):
    names: list[str] = Field(description="Every name counted: the brand's name first.")
    domains: list[str] = Field(description="Every domain counted as the business's own.")
    country: str
    extra_names: list[str]
    extra_domains: list[str]


class AiSearchQuestionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(
        min_length=5,
        max_length=300,
        description="A question a customer would ask an AI assistant. Leave the business's "
        "name out: the point is whether the assistant brings it up.",
    )


class AiSearchQuestionChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: QuestionStatus


class AiSearchQuestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    text: str
    status: QuestionStatus
    created_by: UUID
    created_at: datetime


class AiSearchProviderOut(BaseModel):
    key: ProviderKey
    name: str
    available: bool
    simulated: bool
    needs: str | None = Field(description="What the platform needs before it can be asked.")


class AiSearchCheckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    realm: Realm = "live"


class AiSearchSourceOut(BaseModel):
    url: str
    title: str
    domain: str
    own: bool = Field(description="On one of the business's own domains.")
    competitor_id: UUID | None


class AiSearchCompetitorSeenOut(BaseModel):
    competitor_id: UUID
    name: str
    named: bool
    cited: bool


class AiSearchAnswerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    check_id: UUID
    question_id: UUID
    question: str
    provider: ProviderKey
    status: AnswerStatus
    reason: str | None
    asked_at: datetime | None
    model: str | None
    answer: str | None
    named: bool | None = Field(description="Null until answered.")
    named_as: str | None
    cited: bool | None
    sources: list[AiSearchSourceOut]
    competitors: list[AiSearchCompetitorSeenOut]
    suggestions_html: str | None = Field(
        description="Gemini's Search Suggestions markup; show it with the answer."
    )
    data_realm: str


class AiSearchTallyOut(BaseModel):
    provider: ProviderKey | None = Field(description="Null: every assistant together.")
    asked: int
    answered: MetricValue
    named: MetricValue = Field(description="Sampled answers that named the business.")
    cited: MetricValue = Field(description="Sampled answers that cited the business's site.")
    named_share: MetricValue = Field(description="Percent of the sampled answers.")


class AiSearchRivalOut(BaseModel):
    competitor_id: UUID
    name: str
    answers: int = Field(description="Sampled answers that named this competitor.")


class AiSearchCheckOut(BaseModel):
    id: UUID
    checked_on: date
    status: Literal["running", "done"]
    names: list[str]
    domains: list[str]
    country: str
    requested_by: UUID
    finished_at: datetime | None
    data_realm: str
    created_at: datetime
    method: str = detect.METHOD
    sampled: bool = True
    tallies: list[AiSearchTallyOut]
    competitors: list[AiSearchRivalOut]


class AiSearchCheckDetailOut(AiSearchCheckOut):
    answers: list[AiSearchAnswerOut]


def _mv(kpi: str, value: Any, unit: str, realm: str, kind: str, reason: str) -> MetricValue:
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
        # A share of two measured counts is calculated, not modelled (bug t2-14).
        classification="measured" if kind == "count" else "calculated",
        notes=[SAMPLED],
        data_realm=realm,
    )


NO_SITE = "no website on record to look for: add one in AI search settings"


def tally_out(t: service.Tally, realm: str, domains: list[str]) -> AiSearchTallyOut:
    """``domains``: the check's own domains; with none, "cited" cannot be known, which is
    not the same as none cited (bug t2-8)."""
    none = t.answered == 0
    why = "no assistant answered in this check" if t.asked else "nothing was asked"
    share = None if none else f"{100 * t.named / t.answered:.1f}"
    no_site = not domains
    out = AiSearchTallyOut(
        provider=t.provider,
        asked=t.asked,
        answered=_mv(
            "ai_search_answers", None if none else t.answered, "answers", realm, "count", why
        ),
        named=_mv("ai_search_named", None if none else t.named, "answers", realm, "count", why),
        cited=_mv(
            "ai_search_cited",
            None if none or no_site else t.cited,
            "answers",
            realm,
            "count",
            why if none else NO_SITE,
        ),
        named_share=_mv("ai_search_named_share", share, "percent", realm, "share", why),
    )
    for v in (out.answered, out.named, out.cited, out.named_share):
        v.inputs = {"asked": str(t.asked), "answered": str(t.answered), "named": str(t.named)}
        v.rows = t.answered
    return out


def check_out(row: AiSearchCheck, rows: list[AiSearchAnswer]) -> dict[str, Any]:
    return {
        "id": row.id,
        "checked_on": row.checked_on,
        "status": row.status,
        "names": list(row.names),
        "domains": list(row.domains),
        "country": row.country,
        "requested_by": row.requested_by,
        "finished_at": row.finished_at,
        "data_realm": row.data_realm,
        "created_at": row.created_at,
        "tallies": [tally_out(t, row.data_realm, list(row.domains)) for t in service.tallies(rows)],
        "competitors": service.rivals_named(rows),
    }


def _profile(o: service.Own) -> AiSearchProfileOut:
    return AiSearchProfileOut(
        names=o.names,
        domains=o.domains,
        country=o.country,
        extra_names=o.extra_names,
        extra_domains=o.extra_domains,
    )


class AiSearchTopSourceOut(BaseModel):
    domain: str
    answers: int = Field(description="Sampled answers that cited this site.")


class AiSearchSuggestionOut(BaseModel):
    kind: Literal[advising.KINDS]  # type: ignore[valid-type]
    question_id: UUID
    question: str
    text: str
    missing: list[ProviderKey] = Field(
        description="Assistants whose sampled answer did not name the business."
    )
    answer_ids: list[UUID] = Field(description="The answers this suggestion rests on.")
    page_url: str | None
    sources: list[AiSearchTopSourceOut]
    competitors: list[str]
    issues: list[str]


class AiSearchAdviceOut(BaseModel):
    method: str = advising.METHOD
    sampled: bool = True
    check_id: UUID | None = Field(description="The check it was found in; null before one.")
    checked_on: date | None
    data_realm: Realm
    pages_known: int = Field(description="Pages of the business's own site looked at.")
    suggestions: list[AiSearchSuggestionOut]


@router.get("/ai-search/profile", response_model=AiSearchProfileOut)
async def get_profile(s: Read, maker: Maker) -> Any:
    """The names and domains counted as the business in an answer."""
    async with tenant_session(s.ctx, maker) as session:
        return _profile(await service.own(session, s.brand_id))


@router.put("/ai-search/profile", response_model=AiSearchProfileOut)
async def put_profile(body: AiSearchProfileIn, s: Write, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return _profile(
            await service.set_profile(
                session,
                s.ctx,
                s.brand_id,
                names=body.names,
                domains=body.domains,
                country=body.country,
            )
        )


@router.get("/ai-search/assistants", response_model=list[AiSearchProviderOut])
async def list_assistants(s: Read, request: Request, realm: Realm = "live") -> Any:
    """Which assistants a check can ask, and what a missing one needs."""
    keys = service.keys_from(request.app.state.settings)
    return [
        AiSearchProviderOut(
            key=p.key, name=p.name, available=p.available, simulated=p.simulated, needs=p.needs
        )
        for p in service.providers(realm, keys)
    ]


@router.get("/ai-search-questions", response_model=list[AiSearchQuestionOut])
async def list_questions(s: Read, maker: Maker, status: QuestionStatus | None = None) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await service.questions(session, s.brand_id, status)


@router.post("/ai-search-questions", response_model=AiSearchQuestionOut, status_code=201)
async def add_question(body: AiSearchQuestionIn, s: Write, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await service.add_question(session, s.ctx, s.brand_id, body.text)
        await session.refresh(row)
        return row


@router.get("/ai-search-questions/{question_id}", response_model=AiSearchQuestionOut)
async def get_question(question_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await service.get_question(session, s.brand_id, question_id)


@router.patch("/ai-search-questions/{question_id}", response_model=AiSearchQuestionOut)
async def change_question(
    question_id: UUID, body: AiSearchQuestionChangeIn, s: Write, maker: Maker
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await service.change_question(session, s.ctx, s.brand_id, question_id, body.status)
        await session.refresh(row)
        return row


@router.get("/ai-search-checks", response_model=list[AiSearchCheckOut])
async def list_checks(
    s: Read,
    maker: Maker,
    realm: Realm | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> Any:
    """Checks newest first, each with its tallies (for the trend over weeks)."""
    async with tenant_session(s.ctx, maker) as session:
        found = await service.checks(session, s.brand_id, realm, limit)
        rows = await service.answers(session, [c.id for c in found])
        return [check_out(c, [r for r in rows if r.check_id == c.id]) for c in found]


@router.post("/ai-search-checks", response_model=AiSearchCheckDetailOut, status_code=201)
async def start_check(body: AiSearchCheckIn, s: Write, maker: Maker, request: Request) -> Any:
    """Asks every active question to every assistant that can be reached. One a day. A
    live check is ``running`` until the worker has asked each assistant."""
    keys = service.keys_from(request.app.state.settings)
    async with tenant_session(s.ctx, maker) as session:
        check = await service.start_check(session, s.ctx, s.brand_id, realm=body.realm, keys=keys)
        await session.refresh(check)
        rows = await service.answers(session, [check.id])
        return {**check_out(check, rows), "answers": rows}


@router.get("/ai-search-checks/{check_id}", response_model=AiSearchCheckDetailOut)
async def get_check(check_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        check = await service.get_check(session, s.brand_id, check_id)
        rows = await service.answers(session, [check.id])
        return {**check_out(check, rows), "answers": rows}


@router.get("/ai-search/advice", response_model=AiSearchAdviceOut)
async def get_advice(s: Read, maker: Maker, realm: Realm = "live") -> Any:
    """What to fix, found in code from the newest finished check's sampled answers, the
    business's own pages read into research and its site audit's open issues."""
    async with tenant_session(s.ctx, maker) as session:
        found = await service.advice(session, s.brand_id, realm)
        return AiSearchAdviceOut(
            check_id=found.check.id if found.check else None,
            checked_on=found.check.checked_on if found.check else None,
            data_realm=realm,
            pages_known=found.pages_known,
            suggestions=[
                AiSearchSuggestionOut.model_validate(s_, from_attributes=True)
                for s_ in found.suggestions
            ],
        )
