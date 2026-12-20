from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

BusinessModel = Literal["b2b", "b2c", "d2c", "saas", "marketplace", "services", "other"]


class SeasonalPattern(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: str = Field(max_length=100, description="e.g. 'Oct-Nov', 'Diwali', 'summer holidays'")
    effect: Literal["peak", "high", "normal", "low"]
    note: str | None = Field(default=None, max_length=500)


class CompanyProfileContent(BaseModel):
    """PRD §3.1. Structured where it feeds decisions; free text where it is context."""

    model_config = ConfigDict(extra="forbid")
    legal_identity: str | None = Field(default=None, max_length=300)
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
