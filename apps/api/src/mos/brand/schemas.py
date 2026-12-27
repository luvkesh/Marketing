from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

BusinessModel = Literal["b2b", "b2c", "d2c", "saas", "marketplace", "services", "other"]


class SeasonalPattern(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: str = Field(max_length=100, description="e.g. 'Oct-Nov', 'Diwali', 'summer holidays'")
    effect: Literal["peak", "high", "normal", "low"]
    note: str | None = Field(default=None, max_length=500)


BrandTier = Literal["ultra_luxury", "luxury", "premium", "mid_market", "value", "budget"]
BrandTrait = Literal[
    "youthful",
    "modern",
    "cool",
    "classic",
    "playful",
    "bold",
    "calm",
    "warm",
    "expert",
    "elegant",
    "rebellious",
    "minimal",
    "family",
    "sporty",
    "eco",
    "quirky",
    "local",
    "global",
]
MAX_TRAITS = 5


class BrandStyle(BaseModel):
    """Where the brand sits and how it feels, set by a person (no model decides it). Every
    writer, the Brand Guardian and every picture or video prompt read it through the brand
    card (``mos.creative.brand_card``); the tier also drives the ``brand_fit`` QA check."""

    model_config = ConfigDict(extra="forbid")
    tier: BrandTier | None = Field(default=None, description="Where the brand sits on price.")
    traits: list[BrandTrait] = Field(default_factory=list, max_length=MAX_TRAITS)
    in_their_words: str | None = Field(
        default=None,
        max_length=600,
        description="The brand in its own words, e.g. 'we make older members feel young'.",
    )
    picture_look: str | None = Field(
        default=None,
        max_length=600,
        description="How pictures and videos should look: light, colours, places, people.",
    )
    never: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        default_factory=list, max_length=10, description="Things never to say or show."
    )

    @field_validator("traits")
    @classmethod
    def _unique(cls, traits: list[str]) -> list[str]:
        return list(dict.fromkeys(traits))


class CompanyProfileContent(BaseModel):
    """PRD §3.1. Structured where it feeds decisions; free text where it is context."""

    model_config = ConfigDict(extra="forbid")
    legal_identity: str | None = Field(default=None, max_length=300)
    # The business's postal address. Campaign email footers name the sender with it
    # (CAN-SPAM and bulk-sender guidance ask for one); left out of them when not given.
    postal_address: str | None = Field(default=None, max_length=300)
    industry: str | None = Field(default=None, max_length=200)
    business_category: str | None = Field(default=None, max_length=200)
    # Where the business is found online, given at the start of setup: the site's domain
    # (read only once a person confirms it is theirs) and the Instagram username, without "@".
    website: str | None = Field(default=None, max_length=300)
    instagram: str | None = Field(default=None, max_length=30, pattern=r"^[A-Za-z0-9._]{1,30}$")
    business_models: list[BusinessModel] = []
    products_and_services_summary: str | None = Field(default=None, max_length=4000)
    languages: list[str] = []
    sales_channels: list[str] = []
    unique_selling_propositions: list[str] = []
    strengths: list[str] = []
    weaknesses: list[str] = []
    seasonality: list[SeasonalPattern] = []
    business_objectives_summary: str | None = Field(default=None, max_length=4000)
    marketing_history: str | None = Field(default=None, max_length=8000)
    existing_marketing_assets: list[str] = []
    marketing_budget_summary: str | None = Field(
        default=None,
        max_length=1000,
        description="Narrative only. Enforced budgets live in the budget ledger (P7).",
    )
    # Set on its own page (PUT /style); a profile saved without it keeps the current one.
    brand_style: BrandStyle | None = None
