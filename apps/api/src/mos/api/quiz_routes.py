"""Quiz Hook (``mos.quizzes``): a brand's quizzes, and their public page.

Making, changing and putting a quiz live or closing it needs ``planning.write``; reading
quizzes and their counts ``analytics.read``; the people who answered (names and
addresses) ``contacts.read``. The public page has no sign-in: a signed token names the
quiz and grants nothing but reading it and answering it, and the token of one finished
quiz grants leaving details for that one only.
"""

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.api.http_security import public_key, within_request_limit
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.leads import api as leads
from mos.paylinks import service as paylinks
from mos.paylinks import tokens
from mos.quizzes import service
from mos.quizzes.models import Quiz
from mos.tenancy.models import Organization

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["quizzes"])
public_router = APIRouter(prefix="/api/v1/pay/quiz", tags=["quizzes"])
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
People = Annotated[BrandScope, Depends(brand_scope("contacts.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
Token = Annotated[
    str, Path(min_length=tokens.LENGTH, max_length=tokens.LENGTH, pattern=r"^[A-Za-z0-9_-]+$")
]


class QuizAnswerOut(BaseModel):
    key: str
    text: str
    points: dict[str, int]


class QuizQuestionOut(BaseModel):
    key: str
    text: str
    answers: list[QuizAnswerOut]


class QuizOutcomeOut(BaseModel):
    key: str
    title: str
    text: str
    link_url: str | None
    finished: int = Field(description="Finished quizzes that gave this result.")


class QuizOut(BaseModel):
    id: UUID
    title: str
    intro: str | None
    questions: list[QuizQuestionOut]
    outcomes: list[QuizOutcomeOut]
    asks_email: bool
    asks_phone: bool
    status: Literal["draft", "live", "closed"]
    version: int
    url: str = Field(description="The quiz's public page, to share once it is live.")
    finished: int = Field(description="Times the quiz was finished (a result was shown).")
    left_details: int = Field(description="Finished quizzes where the person left details.")
    email_ok: int = Field(description="Of those, how many ticked offers by email.")
    whatsapp_ok: int = Field(description="Of those, how many ticked offers on WhatsApp.")
    data_realm: str
    created_at: datetime
    published_at: datetime | None
    closed_at: datetime | None


class QuizResponseOut(BaseModel):
    id: UUID
    outcome_key: str
    quiz_version: int
    contact_id: UUID | None
    name: str | None
    has_email: bool
    has_phone: bool
    email_ok: bool
    whatsapp_ok: bool
    details_at: datetime | None
    created_at: datetime


class QuizStatusIn(BaseModel):
    status: Literal["live", "closed"]


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _url(settings: Settings, row: Quiz) -> str:
    token = tokens.token(
        settings.payment_link_token_key, row.organization_id, row.id, tokens.QUIZ_PURPOSE
    )
    return f"{settings.payment_page_base}/quiz/{token}"


def _out(
    settings: Settings,
    row: Quiz,
    counts: service.Counts | None,
    by_outcome: dict[str, int] | None = None,
) -> QuizOut:
    c = counts or service.Counts(0, 0, 0, 0)
    shown = by_outcome or {}
    return QuizOut(
        id=row.id,
        title=row.title,
        intro=row.intro,
        questions=[QuizQuestionOut.model_validate(q) for q in row.questions],
        outcomes=[QuizOutcomeOut(**o, finished=shown.get(o["key"], 0)) for o in row.outcomes],
        asks_email=row.asks_email,
        asks_phone=row.asks_phone,
        status=row.status,
        version=row.version,
        url=_url(settings, row),
        finished=c.finished,
        left_details=c.left_details,
        email_ok=c.email_ok,
        whatsapp_ok=c.whatsapp_ok,
        data_realm=row.data_realm,
        created_at=row.created_at,
        published_at=row.published_at,
        closed_at=row.closed_at,
    )


async def _one(session: AsyncSession, settings: Settings, row: Quiz) -> QuizOut:
    counts = await service.counts(session, row.brand_id, [row.id])
    by_outcome = await service.outcome_counts(session, row)
    return _out(settings, row, counts.get(row.id), by_outcome)


@router.get("/quizzes", response_model=list[QuizOut])
async def list_quizzes(s: Read, request: Request, maker: Maker) -> list[QuizOut]:
    settings = _settings(request)
    async with tenant_session(s.ctx, maker) as session:
        rows = await service.listed(session, s.brand_id)
        counts = await service.counts(session, s.brand_id, [r.id for r in rows])
        return [_out(settings, r, counts.get(r.id)) for r in rows]


@router.post("/quizzes", response_model=QuizOut, status_code=201)
async def create_quiz(body: service.QuizIn, s: Write, request: Request, maker: Maker) -> QuizOut:
    """Saves a draft quiz. It is on its page only once it is put live."""
    async with tenant_session(s.ctx, maker) as session:
        org = await session.get(Organization, s.ctx.org_id)
        if org is None:
            raise not_found("organization")
        row = await service.create(session, s.ctx, s.brand_id, body, realm=org.data_realm)
        return _out(_settings(request), row, None)


@router.get("/quizzes/{quiz_id}", response_model=QuizOut)
async def read_quiz(quiz_id: UUID, s: Read, request: Request, maker: Maker) -> QuizOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await service.get(session, s.brand_id, quiz_id)
        return await _one(session, _settings(request), row)


@router.put("/quizzes/{quiz_id}", response_model=QuizOut)
async def update_quiz(
    quiz_id: UUID, body: service.QuizIn, s: Write, request: Request, maker: Maker
) -> QuizOut:
    """Changes the quiz. Once it has been live, a change is a new version; answers given
    before keep the version they were given under."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.update(session, s.ctx, s.brand_id, quiz_id, body)
        return await _one(session, _settings(request), row)


@router.post("/quizzes/{quiz_id}/status", response_model=QuizOut)
async def set_quiz_status(
    quiz_id: UUID, body: QuizStatusIn, s: Write, request: Request, maker: Maker
) -> QuizOut:
    """``live`` puts it on its page (again); ``closed`` ends it (the page says so)."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.set_status(session, s.ctx, s.brand_id, quiz_id, body.status)
        return await _one(session, _settings(request), row)


@router.get("/quizzes/{quiz_id}/responses", response_model=list[QuizResponseOut])
async def list_quiz_responses(quiz_id: UUID, s: People, maker: Maker) -> list[QuizResponseOut]:
    """The newest 50 finished quizzes, with who left details. Addresses are not shown here:
    the contact's own page has them."""
    async with tenant_session(s.ctx, maker) as session:
        quiz = await service.get(session, s.brand_id, quiz_id)
        return [
            QuizResponseOut(
                id=a.response.id,
                outcome_key=a.response.outcome_key,
                quiz_version=a.response.quiz_version,
                contact_id=a.response.contact_id,
                name=a.contact.name if a.contact else None,
                has_email=bool(a.contact and a.contact.email),
                has_phone=bool(a.contact and a.contact.phone),
                email_ok=a.response.email_ok,
                whatsapp_ok=a.response.whatsapp_ok,
                details_at=a.response.details_at,
                created_at=a.response.created_at,
            )
            for a in await service.responses(session, quiz)
        ]


# --- the public page ------------------------------------------------------------------------


class PublicQuizAnswerOut(BaseModel):
    key: str
    text: str


class PublicQuizQuestionOut(BaseModel):
    key: str
    text: str
    answers: list[PublicQuizAnswerOut]


class PublicQuizOut(BaseModel):
    brand: str
    title: str
    intro: str | None
    status: Literal["live", "closed"]
    questions: list[PublicQuizQuestionOut] = Field(description="Empty once the quiz has ended.")
    asks_email: bool
    asks_phone: bool
    notice: str = Field(description="What the page says beside the details form.")


class QuizAnswersIn(BaseModel):
    answers: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(
        min_length=1, max_length=service.MAX_QUESTIONS
    )


class QuizResultOut(BaseModel):
    title: str
    text: str
    link_url: str | None
    answer_token: str = Field(description="To leave details for this result, within a day.")


class PublicQuizResultOut(BaseModel):
    title: str
    text: str
    link_url: str | None
    details_given: bool = Field(description="The person has left their details already.")
    details_open: bool = Field(description="Details can still be left (within a day).")


class QuizDetailsBody(BaseModel):
    answer_token: Annotated[str, Field(min_length=tokens.LENGTH, max_length=tokens.LENGTH)]
    name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    email_ok: bool = Field(default=False, description="Ticked: offers by email.")
    whatsapp_ok: bool = Field(default=False, description="Ticked: offers on WhatsApp.")


class QuizDetailsOut(BaseModel):
    kept: bool


async def _limited(request: Request, kind: str, target: str) -> None:
    """Visitors have no account, so the request limit is per quiz: a loop cannot fill a
    brand's contacts. Over it, a 429."""
    settings = _settings(request)
    if not await within_request_limit(
        request.app.state.rate_limiter,
        public_key(kind, target),
        per_minute=settings.api_rate_limit_per_minute,
        burst=settings.api_rate_limit_burst,
    ):
        raise ProblemError(429, "too_many_requests", "too many answers at once; try again soon")


def _read(settings: Settings, token: str) -> tuple[UUID, UUID]:
    found = tokens.read(settings.payment_link_token_key, token, tokens.QUIZ_PURPOSE)
    if found is None:
        raise not_found("quiz")
    return found


async def _public_quiz(session: AsyncSession, org_id: UUID, quiz_id: UUID) -> Quiz:
    """A quiz that has been live (a draft is not on its page) of an active organization."""
    row = await session.get(Quiz, quiz_id)
    if row is None or row.status == "draft" or not await paylinks.serving(session, org_id):
        raise not_found("quiz")
    return row


def _system(org_id: UUID) -> OrgContext:
    return OrgContext(org_id, "system", None)


@public_router.get("/{token}", response_model=PublicQuizOut)
async def read_public_quiz(token: Token, request: Request, maker: Maker) -> PublicQuizOut:
    """What the quiz's page shows. Changes nothing. 404 for a quiz that is not ours, a
    draft, or one of an organization that is not active."""
    org_id, quiz_id = _read(_settings(request), token)
    async with tenant_session(_system(org_id), maker) as session:
        row = await _public_quiz(session, org_id, quiz_id)
        brand = await service.brand_name(session, row.brand_id)
        live = row.status == "live"
        return PublicQuizOut(
            brand=brand,
            title=row.title,
            intro=row.intro,
            status="live" if live else "closed",
            questions=[
                PublicQuizQuestionOut(
                    key=q["key"],
                    text=q["text"],
                    answers=[
                        PublicQuizAnswerOut(key=a["key"], text=a["text"]) for a in q["answers"]
                    ],
                )
                for q in row.questions
            ]
            if live
            else [],
            asks_email=row.asks_email,
            asks_phone=row.asks_phone,
            notice=service.notice_words(brand),
        )


@public_router.post("/{token}/answers", response_model=QuizResultOut)
async def answer_public_quiz(
    token: Token, body: QuizAnswersIn, request: Request, maker: Maker
) -> QuizResultOut:
    """Works out the result of one answer per question and keeps it. 409 ``quiz_closed``
    once the quiz has ended; 422 ``invalid_answers`` for answers that do not fit."""
    settings = _settings(request)
    org_id, quiz_id = _read(settings, token)
    await _limited(request, "quiz", str(quiz_id))
    async with tenant_session(_system(org_id), maker) as session:
        row = await _public_quiz(session, org_id, quiz_id)
        response = await service.answer(session, _system(org_id), row, body.answers)
        outcome = next(o for o in row.outcomes if o["key"] == response.outcome_key)
        return QuizResultOut(
            title=outcome["title"],
            text=outcome["text"],
            link_url=outcome["link_url"],
            answer_token=tokens.token(
                settings.payment_link_token_key, org_id, response.id, tokens.QUIZ_ANSWER_PURPOSE
            ),
        )


@public_router.get("/{token}/answers/{answer_token}", response_model=PublicQuizResultOut)
async def read_public_result(
    token: Token, answer_token: Token, request: Request, maker: Maker
) -> PublicQuizResultOut:
    """The result of one finished quiz, to show it again (the page after answering).
    Changes nothing. 404 for an answer that is not this quiz's."""
    settings = _settings(request)
    org_id, quiz_id = _read(settings, token)
    answered = tokens.read(
        settings.payment_link_token_key, answer_token, tokens.QUIZ_ANSWER_PURPOSE
    )
    if answered is None or answered[0] != org_id:
        raise not_found("answer")
    async with tenant_session(_system(org_id), maker) as session:
        quiz = await _public_quiz(session, org_id, quiz_id)
        response = await service.response_of(session, quiz, answered[1])
        outcome = next((o for o in quiz.outcomes if o["key"] == response.outcome_key), None)
        if outcome is None:  # the result was taken out of the quiz since
            outcome = {"title": "Your result", "text": "", "link_url": None}
        return PublicQuizResultOut(
            title=outcome["title"],
            text=outcome["text"],
            link_url=outcome["link_url"],
            details_given=response.details_at is not None,
            details_open=service.details_open(quiz, response),
        )


@public_router.post("/{token}/details", response_model=QuizDetailsOut)
async def leave_quiz_details(
    token: Token, body: QuizDetailsBody, request: Request, maker: Maker
) -> QuizDetailsOut:
    """The person's name and address for one finished quiz (once, within a day), and the
    boxes they ticked. 409 ``details_given`` the second time; 422 ``invalid_email`` or
    ``invalid_phone`` for an address that cannot be read."""
    settings = _settings(request)
    org_id, quiz_id = _read(settings, token)
    answered = tokens.read(
        settings.payment_link_token_key, body.answer_token, tokens.QUIZ_ANSWER_PURPOSE
    )
    if answered is None or answered[0] != org_id:
        raise not_found("answer")
    await _limited(request, "quiz-details", str(quiz_id))
    async with tenant_session(_system(org_id), maker) as session:
        quiz = await _public_quiz(session, org_id, quiz_id)
        row = await service.leave_details(
            session,
            _system(org_id),
            quiz,
            answered[1],
            service.DetailsIn(
                name=body.name,
                email=body.email,
                phone=body.phone,
                email_ok=body.email_ok,
                whatsapp_ok=body.whatsapp_ok,
            ),
        )
        # Lead Hunter: a finished quiz with details is a buying sign on that contact.
        if row.contact_id is not None:
            result = next((o for o in quiz.outcomes if o.get("key") == row.outcome_key), None)
            title = str(result.get("title")) if result else row.outcome_key
            await leads.note_contact_signal(
                session,
                _system(org_id),
                quiz.brand_id,
                contact_id=row.contact_id,
                kind="quiz_completed",
                source_id=row.id,
                reason=f"Finished the quiz “{quiz.title}”: {title}"[:300],
                now=row.details_at or datetime.now(UTC),
            )
        return QuizDetailsOut(kept=True)
