"""QA reviews (backlog 4.4.1): the deterministic checks' results for a version of a brief, of
master content or of a channel adaptation, and AI reviews (stage ``final``, 4.4.2). Reading
needs ``brand.read``; running the checks again needs ``creative.write``. Sending a brief for
review, or master content or an adaptation to QA, runs them too."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.creative import qa
from mos.creative.checks import REGISTRY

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
