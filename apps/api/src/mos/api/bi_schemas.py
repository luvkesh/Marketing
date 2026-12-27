import json
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from mos.brand.schemas import BrandStyle, CompanyProfileContent
from mos.core import places
from mos.core.money import CurrencyCode
from mos.core.names import VisibleName
from mos.languages.models import LANGUAGES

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


# A section's words go into every agent's prompt: a long one crowds out the rest.
MAX_GUIDELINE_CHARS = 20_000


class GuidelineIn(BaseModel):
    content: dict[str, Any]

    @field_validator("content")
    @classmethod
    def _not_too_long(cls, v: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(v, ensure_ascii=False)) > MAX_GUIDELINE_CHARS + 100:
            raise ValueError(f"a section can be at most {MAX_GUIDELINE_CHARS:,} characters long")
        return v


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

    @field_validator("markets")
    @classmethod
    def _iso(cls, v: list[str] | None) -> list[str] | None:
        # The same rule as a new statement: an edit used to store any text as a market.
        if v is not None and any(len(m) != 2 or not m.isupper() for m in v):
            raise ValueError("markets must be ISO 3166-1 alpha-2 codes")
        return v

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
    # The signed-in person may approve or reject it: they hold claims.approve and did not
    # write, change or send it (brand.service.claim_decisions).
    you_may_decide: bool = False
    # They wrote or sent it and nobody else who can see the brand may approve statements, so
    # they may approve it themselves with the tick (ADR-030).
    you_may_self_approve: bool = False
    # Approved by one of its writers under ADR-030 (derived from the audit log, not stored).
    self_approved: bool = False


class ClaimAction(BaseModel):
    action: Literal["submit", "approve", "reject", "retire"]
    note: str | None = Field(default=None, max_length=2000)
    # The writer's tick to approve their own statement when nobody else can (ADR-030).
    self_approve: bool = False


Availability = Literal[
    "in_stock", "limited", "out_of_stock", "preorder", "discontinued", "not_applicable"
]


# The column is a BIGINT: a larger amount was a server error. A trillion units of any
# currency is far above any real price.
MAX_PRICE_MINOR = 10**17


class ProductIn(BaseModel):
    sku: str = Field(min_length=1, max_length=100)
    name: VisibleName = Field(min_length=1, max_length=300)
    category: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=20_000)
    currency: CurrencyCode
    price_minor: int | None = Field(default=None, ge=0, le=MAX_PRICE_MINOR)
    unit_cost_minor: int | None = Field(default=None, ge=0, le=MAX_PRICE_MINOR)
    availability: Availability = "not_applicable"
    inventory_source: str | None = Field(default=None, max_length=100)


class ProductPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=300)
    category: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=20_000)
    price_minor: int | None = Field(default=None, ge=0, le=MAX_PRICE_MINOR)
    unit_cost_minor: int | None = Field(default=None, ge=0, le=MAX_PRICE_MINOR)
    availability: Availability | None = None
    inventory_source: str | None = Field(default=None, max_length=100)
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
    archived_updated: int = Field(
        default=0,
        description="Of the updated products, those archived: they were updated and stay archived.",
    )


class MarketIn(BaseModel):
    """A market: a country, optionally a region's name, the states and cities in it ads and
    content are for (``places``, ``mos.core.places``; none: the whole country), the
    languages its content is in (at least one, brand language codes such as ta-IN) and its
    currency."""

    country: str = Iso2
    region: str = Field(default="", max_length=100)
    places: list[str] = Field(default=[], max_length=50)
    languages: list[Annotated[str, Field(min_length=2, max_length=16)]] = Field(
        default=[], max_length=50, validate_default=True
    )
    currency: CurrencyCode
    status: Literal["active", "planned", "paused", "exited"] = "active"

    @field_validator("country")
    @classmethod
    def _country(cls, value: str) -> str:
        return places.known_country(value)

    @field_validator("region")
    @classmethod
    def _region(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("languages")
    @classmethod
    def _languages(cls, value: list[str]) -> list[str]:
        found = list(dict.fromkeys(x.strip() for x in value if x.strip()))
        unknown = [x for x in found if x not in LANGUAGES]
        if unknown:
            raise ValueError(
                f"{', '.join(unknown)} is not a language the app writes in, for example ta-IN"
            )
        if not found:
            raise ValueError("tick at least one language for this market")
        return found

    @model_validator(mode="after")
    def _places_in_country(self) -> "MarketIn":
        found = places.normalize(self.places) if self.places else []
        outside = [c for c in found if places.parse(c).country != self.country]
        if outside:
            raise ValueError(f"{', '.join(outside)} is not in {self.country}")
        if self.country in found:
            raise ValueError("the whole country needs no places: leave them out")
        self.places = found
        self.languages = list(dict.fromkeys(x.strip() for x in self.languages if x.strip()))
        return self


class MarketOut(Orm, MarketIn):
    # What is stored is shown as it is, even a code saved before codes were checked.
    currency: str
    id: UUID

    @field_validator("country")
    @classmethod
    def _country(cls, value: str) -> str:
        return value

    @field_validator("region")
    @classmethod
    def _region(cls, value: str) -> str:
        return value

    @field_validator("languages")
    @classmethod
    def _languages(cls, value: list[str]) -> list[str]:
        return value


class CompetitorIn(BaseModel):
    name: VisibleName = Field(min_length=1, max_length=200)
    domains: list[str] = []
    social_handles: dict[str, str] = {}
    notes: str | None = Field(default=None, max_length=5000)


class CompetitorOut(Orm, CompetitorIn):
    id: UUID
    # What is stored is shown as it is, even a name or notes saved before they were checked.
    name: str
    notes: str | None = None


class CompetitorLogoOut(BaseModel):
    url: str | None = Field(
        description="The logo's address on the competitor's own website (https), or null when "
        "it has no website, declares no logo or cannot be read: show a stand-in picture."
    )


class AdAccountDetailIn(BaseModel):
    """A brand's ad account as the company gives it: identifiers only, never a credential.

    Meta: the ad account ID (``act_`` and spaces are dropped) and, if known, the business
    portfolio ID. Google Ads: the 10-digit customer ID (dashes dropped) and, if the account
    sits under one, the manager account ID.
    """

    platform: Literal["meta_ads", "google_ads"]
    account_ref: str = Field(min_length=1, max_length=40)
    manager_ref: str | None = Field(default=None, max_length=40)
    display_name: str | None = Field(default=None, max_length=200)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("account_ref", "manager_ref", mode="before")
    @classmethod
    def _digits_only(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        cleaned = value.strip().lower().removeprefix("act_").replace("-", "").replace(" ", "")
        return cleaned or None

    @model_validator(mode="after")
    def _platform_ids(self) -> "AdAccountDetailIn":
        refs = [("account_ref", self.account_ref), ("manager_ref", self.manager_ref)]
        for field, ref in refs:
            if ref is None:
                continue
            if self.platform == "google_ads" and not re.fullmatch(r"[0-9]{10}", ref):
                raise ValueError(f"{field}: a Google Ads ID has 10 digits, like 123-456-7890")
            if self.platform == "meta_ads" and not re.fullmatch(r"[0-9]{5,20}", ref):
                raise ValueError(f"{field}: a Meta ID is a number, like 1234567890")
        return self


class AdAccountDetailOut(Orm, AdAccountDetailIn):
    id: UUID


JourneyStage = Literal["awareness", "consideration", "conversion", "retention", "advocacy"]


# How long a customer group's words may be: a pasted page or tracking string is not a
# description, and a 5,000-character word stretched the page (bug sweep F12).
AUDIENCE_DESCRIPTION_MAX = 2000
AUDIENCE_TEXT_MAX = 1000
AUDIENCE_LIST_MAX = 50


class AudienceIn(BaseModel):
    name: VisibleName = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=AUDIENCE_DESCRIPTION_MAX)
    definition: dict[str, Any] = Field(default_factory=dict, max_length=40)
    journey_stage: JourneyStage | None = None

    @field_validator("definition")
    @classmethod
    def _definition_sizes(cls, value: dict[str, Any]) -> dict[str, Any]:
        """Each detail is a short text or a list of at most 50 short texts."""
        for key, item in value.items():
            items = item if isinstance(item, list) else [item]
            if isinstance(item, list) and len(item) > AUDIENCE_LIST_MAX:
                raise ValueError(f"{key}: at most {AUDIENCE_LIST_MAX} entries")
            for entry in items:
                if isinstance(entry, str) and len(entry) > AUDIENCE_TEXT_MAX:
                    raise ValueError(f"{key}: at most {AUDIENCE_TEXT_MAX} characters")
        return value


class BrandStyleOut(BaseModel):
    style: BrandStyle | None
    card: str | None = Field(description="What every writer and the Brand Guardian read.")
    picture_look: str | None = Field(description="Added to picture and video prompts.")
    profile_version: int | None
    core_groups: int = Field(description="Confirmed customer groups marked main.")
    niche_groups: int = Field(description="Confirmed customer groups marked niche.")


class AudienceOut(Orm):
    id: UUID
    name: str
    description: str | None
    definition: dict[str, Any]
    journey_stage: str | None
    source: str
    status: str
