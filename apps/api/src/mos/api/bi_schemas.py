from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from mos.brand.schemas import CompanyProfileContent

Iso2 = Field(pattern=r"^[A-Z]{2}$")
Iso3 = Field(pattern=r"^[A-Z]{3}$")


class Orm(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ProfileVersionOut(Orm):
    version: int
    is_current: bool
    content: CompanyProfileContent
    created_by_type: str
    created_by_id: UUID | None
    created_at: datetime


class ProfileDiffOut(BaseModel):
    from_version: int
    to_version: int
    changes: dict[str, dict[str, Any]]


class GuidelineOut(Orm):
    id: UUID
    section: str
    version: int
    status: Literal["confirmed", "ai_proposed", "rejected"]
    is_current: bool
    content: dict[str, Any]
    rationale: str | None
    source_refs: list[str]
    created_by_type: str
    created_at: datetime
    decided_by: UUID | None
    decided_at: datetime | None


class GuidelinesOverview(BaseModel):
    confirmed: list[GuidelineOut]
    pending_proposals: list[GuidelineOut]
    missing_sections: list[str]


class GuidelineIn(BaseModel):
    content: dict[str, Any]


class ProposalDecision(BaseModel):
    accept: bool


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["url", "document", "study", "certification", "internal_data", "note"]
    ref: str = Field(min_length=1, max_length=2000)
    description: str | None = Field(default=None, max_length=1000)


def _disclosure(value: str | None) -> str | None:
    """One line, single spaced; empty means none."""
    return " ".join(value.split()) or None if value is not None else None


class ClaimIn(BaseModel):
    claim_text: str = Field(min_length=3, max_length=2000)
    disclosure: str | None = Field(default=None, max_length=500)
    evidence: list[Evidence] = []
    no_evidence_acknowledged: bool = False
    markets: list[str] = []
    valid_from: date | None = None
    valid_to: date | None = None

    @field_validator("markets")
    @classmethod
    def _iso(cls, v: list[str]) -> list[str]:
        if any(len(m) != 2 or not m.isupper() for m in v):
            raise ValueError("markets must be ISO 3166-1 alpha-2 codes")
        return v

    @field_validator("disclosure")
    @classmethod
    def _one_line(cls, v: str | None) -> str | None:
        return _disclosure(v)


class ClaimPatch(BaseModel):
    claim_text: str | None = Field(default=None, min_length=3, max_length=2000)
    disclosure: str | None = Field(default=None, max_length=500)
    evidence: list[Evidence] | None = None
    no_evidence_acknowledged: bool | None = None
    markets: list[str] | None = None
    valid_from: date | None = None
    valid_to: date | None = None

    @field_validator("disclosure")
    @classmethod
    def _one_line(cls, v: str | None) -> str | None:
        return _disclosure(v)


class ClaimOut(Orm):
    id: UUID
    claim_text: str
    disclosure: str | None
    evidence: list[dict[str, Any]]
    no_evidence_acknowledged: bool
    markets: list[str]
    valid_from: date | None
    valid_to: date | None
    status: str
    decided_by: UUID | None
    decided_at: datetime | None
    decision_note: str | None


class ClaimAction(BaseModel):
    action: Literal["submit", "approve", "reject", "retire"]
    note: str | None = Field(default=None, max_length=2000)


Availability = Literal[
    "in_stock", "limited", "out_of_stock", "preorder", "discontinued", "not_applicable"
]


class ProductIn(BaseModel):
    sku: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=300)
    category: str | None = None
    description: str | None = None
    currency: str = Iso3
    price_minor: int | None = Field(default=None, ge=0)
    unit_cost_minor: int | None = Field(default=None, ge=0)
    availability: Availability = "not_applicable"
    inventory_source: str | None = None


class ProductPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=300)
    category: str | None = None
    description: str | None = None
    price_minor: int | None = Field(default=None, ge=0)
    unit_cost_minor: int | None = Field(default=None, ge=0)
    availability: Availability | None = None
    inventory_source: str | None = None
    status: Literal["active", "archived"] | None = None


class MarginOut(BaseModel):
    value_pct: Decimal | None
    status: Literal["ok", "unavailable"]
    reason: str | None


class ProductOut(Orm):
    id: UUID
    sku: str
    name: str
    category: str | None
    description: str | None
    currency: str
    price_minor: int | None
    unit_cost_minor: int | None
    availability: str
    inventory_source: str | None
    status: str
    gross_margin: MarginOut | None = None


class ImportOut(BaseModel):
    created: int
    updated: int
    errors: list[dict[str, Any]]


class MarketIn(BaseModel):
    country: str = Iso2
    region: str = ""
    languages: list[str] = []
    currency: str = Iso3
    status: Literal["active", "planned", "paused", "exited"] = "active"


class MarketOut(Orm, MarketIn):
    id: UUID


class CompetitorIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    domains: list[str] = []
    social_handles: dict[str, str] = {}
    notes: str | None = None


class CompetitorOut(Orm, CompetitorIn):
    id: UUID


JourneyStage = Literal["awareness", "consideration", "conversion", "retention", "advocacy"]


class AudienceIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    definition: dict[str, Any] = {}
    journey_stage: JourneyStage | None = None


class AudienceOut(Orm):
    id: UUID
    name: str
    description: str | None
    definition: dict[str, Any]
    journey_stage: str | None
    source: str
    status: str
