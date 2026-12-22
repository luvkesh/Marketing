"""QA reviews (backlog 4.4.1): the deterministic checks' results for a version of a brief, of
master content or of a channel adaptation, and AI reviews (stage ``final``, 4.4.2) by the QA
team (the Brand Guardian and the content critic, Q.1). Reading needs ``brand.read``; running
the checks again needs ``creative.write``. Sending a brief for review, or master content or
an adaptation to QA, runs them too; a person's own version sent to QA gets a QA team run."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.creative import qa, qa_team
from mos.creative.checks import REGISTRY
from mos.creative.models import MasterContent

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["qa"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Subject = Literal["content_brief", "master_content", "channel_adaptation"]


class QaFindingOut(BaseModel):
    field: str = Field(description='The field, e.g. "body" or "claim_ids[0]".')
    rule: str
    excerpt: str | None
    severity: Literal["blocking", "major", "minor"] | None = Field(
        default=None, description="AI review issues only."
    )
    suggestion: str | None = Field(default=None, description="AI review issues only.")
    lens: str | None = Field(
        default=None, description="Content critic only: what the issue is about (clarity, hook...)."
    )
    problem: str | None = Field(default=None, description="Content critic only.")
    replacement: str | None = Field(
        default=None,
        description="Content critic only: the text to put in place of ``excerpt`` (one click).",
    )
    advice: str | None = Field(
        default=None, description="Content critic only: how to improve, with no exact words."
    )


class QaCheckOut(BaseModel):
    check: str = Field(description="A check's key, or the reviewing agent's id (AI review).")
    version: int
    outcome: Literal["passed", "failed"]
    findings: list[QaFindingOut]
    verdict: Literal["pass", "revise", "reject"] | None = Field(
        default=None, description="AI review only."
    )
    confidence: Literal["low", "medium", "high"] | None = Field(
        default=None, description="AI review only."
    )
    score: int | None = Field(default=None, description="Content critic only: out of 100.")
    strictness: Literal["strict", "moderate"] | None = Field(
        default=None,
        description="Content critic only: strict on the AI team's work, moderate on a person's.",
    )
    made_by: Literal["ai_team", "person"] | None = None
    applied: bool = Field(
        default=True,
        description="False when the version gave the check nothing to look at (no pictures,"
        " no named claims...); it then passed without checking anything.",
    )
    strengths: list[str] = Field(default_factory=list, description="Content critic only.")


class QaReviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    subject_type: Subject
    content_brief_id: UUID | None
    master_content_id: UUID | None
    channel_adaptation_id: UUID | None
    stage: Literal["brief", "draft", "final", "pre_publish"]
    outcome: Literal["passed", "failed"]
    checks: list[QaCheckOut]
    check_versions: list[str]
    requested_by_type: str
    requested_by_id: UUID | None
    agent_execution_id: UUID | None = Field(description="The reviewing agent's run (AI review).")
    created_at: datetime


class QaReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject_type: Subject
    subject_id: UUID


class QaCheckInfo(BaseModel):
    check: str
    version: int
    subjects: list[Subject]


@router.get("/qa-checks", response_model=list[QaCheckInfo])
async def list_qa_checks(s: Read) -> list[QaCheckInfo]:
    """The deterministic checks and their versions, in the order they run."""
    del s
    return [
        QaCheckInfo(check=c.key, version=c.version, subjects=sorted(c.subjects)) for c in REGISTRY
    ]


@router.get("/qa-reviews", response_model=list[QaReviewOut])
async def list_qa_reviews(
    subject_type: Subject, subject_id: UUID, s: Read, maker: Maker
) -> list[QaReviewOut]:
    """Newest first; the first decides whether the version can be approved."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await qa.reviews(session, s.brand_id, subject_type, subject_id)
        return [QaReviewOut.model_validate(r) for r in rows]


class AssetQaOut(BaseModel):
    """One QA review of an adaptation version that shows the asset version."""

    channel_adaptation_id: UUID
    channel: str
    format: str
    adaptation_version: int
    adaptation_status: str
    position: int = Field(description="The asset version's place among the adaptation's media.")
    review: QaReviewOut


@router.get("/asset-versions/{version_id}/qa-history", response_model=list[AssetQaOut])
async def asset_qa_history(version_id: UUID, s: Read, maker: Maker) -> list[AssetQaOut]:
    """The QA reviews of every adaptation version that shows this asset version, newest
    first (at most 200); 404 for a version of another brand."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await qa.asset_history(session, s.brand_id, version_id)
        return [
            AssetQaOut(
                channel_adaptation_id=r.adaptation.id,
                channel=r.adaptation.channel,
                format=r.adaptation.format,
                adaptation_version=r.adaptation.version,
                adaptation_status=r.adaptation.status,
                position=r.position,
                review=QaReviewOut.model_validate(r.review),
            )
            for r in rows
        ]


@router.post("/qa-reviews", response_model=QaReviewOut, status_code=201)
async def run_qa_review(body: QaReviewIn, s: Write, maker: Maker) -> QaReviewOut:
    """Run the checks again on the version as it is now (for example after the prohibited
    terms or a claim changed)."""
    async with tenant_session(s.ctx, maker) as session:
        row = await qa.review(session, s.ctx, s.brand_id, body.subject_type, body.subject_id)
        await session.refresh(row)
        return QaReviewOut.model_validate(row)


# --- The QA team (backlog Q.1) ---------------------------------------------------------------

Version = Literal["master_content", "channel_adaptation"]


class QaReviewerOut(BaseModel):
    agent_id: str
    active: bool = Field(description="Whether it reviews now (it needs a passing evaluation).")


class QaTeamOut(BaseModel):
    reviewers: list[QaReviewerOut]
    strict_score: int = Field(description="The score the AI team's work needs to pass.")


class QaTeamRunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject_type: Version
    subject_id: UUID


class QaTeamRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    subject_type: Version
    version_id: UUID
    reviewers: list[str]
    trigger: Literal["asked", "sent_to_qa", "ai_notes"]
    status: Literal["requested", "working", "done", "failed"]
    outcome: dict[str, Any] = Field(
        description='"checks": "passed" | "failed", and per reviewer {"outcome", "review_id"'
        ' or "why"}.'
    )
    reason: str | None
    created_at: datetime
    finished_at: datetime | None


class FixesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    findings: list[int] | None = Field(
        default=None, max_length=50, description="Positions of the findings; all when left out."
    )
    ai: bool = Field(
        default=False, description="Also have the AI note editor handle every open note now."
    )


class FixesOut(BaseModel):
    subject_type: Version
    subject_id: UUID = Field(description="The version the notes are on.")
    note_ids: list[UUID] = Field(description="The notes added (one already open is not).")
    note_run_id: UUID | None = Field(description="The AI note editor's run, when asked.")


@router.get("/qa-team", response_model=QaTeamOut)
async def get_qa_team(s: Read) -> QaTeamOut:
    """The QA team's reviewers in the order they read a version, and which are on."""
    del s
    return QaTeamOut(
        reviewers=[QaReviewerOut(agent_id=a, active=qa_team.active(a)) for a in qa_team.TEAM],
        strict_score=qa_team.STRICT_SCORE,
    )


@router.post("/qa-team/runs", response_model=QaTeamRunOut, status_code=202)
async def ask_qa_team(body: QaTeamRunIn, s: Read, maker: Maker) -> QaTeamRunOut:
    """A person who may write or approve asks the QA team to review a draft version (in
    draft or in QA): the checks run again, then each active reviewer reads it and its
    verdict is kept as an AI review. An open run on the version is returned as it is. 409
    ``qa_team_unavailable`` (no reviewer is active) or ``version_closed``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await qa_team.ask(session, s.ctx, s.brand_id, body.subject_type, body.subject_id)
        await session.refresh(row)
        return QaTeamRunOut.model_validate(row)


@router.get("/qa-team/runs", response_model=list[QaTeamRunOut])
async def list_qa_team_runs(
    subject_type: Version, subject_id: UUID, s: Read, maker: Maker
) -> list[QaTeamRunOut]:
    """The QA team's runs on the version, newest first (at most 5)."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await qa_team.runs(session, s.brand_id, subject_type, subject_id)
        return [QaTeamRunOut.model_validate(r) for r in rows]


@router.post("/qa-reviews/{review_id}/fixes", response_model=FixesOut, status_code=201)
async def fix_qa_findings(review_id: UUID, body: FixesIn, s: Read, maker: Maker) -> FixesOut:
    """Turns findings of an AI review or of the rule checks into notes on the version, in the
    asking person's name (``creative.write`` or ``content.approve``): a suggested change
    where the exact words are known, else a comment. With ``ai`` (``creative.write``), the
    version goes back to draft when it is in QA and the AI note editor handles every open
    note; its new version is reviewed by the QA team again. 422 ``not_a_team_review`` or
    ``no_findings``; 409 ``editor_unavailable``, ``version_closed`` or ``notes_in_progress``."""
    async with tenant_session(s.ctx, maker) as session:
        version, notes, run = await qa_team.fixes(
            session,
            s.ctx,
            s.brand_id,
            review_id,
            findings=body.findings,
            ai=body.ai,
            now=datetime.now(UTC),
        )
        return FixesOut(
            subject_type=(
                "master_content" if isinstance(version, MasterContent) else "channel_adaptation"
            ),
            subject_id=version.id,
            note_ids=[n.id for n in notes],
            note_run_id=None if run is None else run.id,
        )
