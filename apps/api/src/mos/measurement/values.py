"""The ``MetricValue`` envelope every number leaves the API in (CLAUDE.md constraint 7)."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

Classification = Literal["measured", "calculated", "estimated", "forecast", "proxy", "unavailable"]


class MetricValue(BaseModel):
    kpi: str
    version: int
    status: Literal["ok", "unavailable"]
    # A decimal string, so no client ever sees a float approximation.
    value: str | None
    unit: str
    currency: str | None = None
    classification: Classification
    reason: str | None = Field(default=None, description="Why the value is unavailable.")
    notes: list[str] = Field(default_factory=list)
    # The summed inputs the formula used (money in minor units), for the explain view.
    inputs: dict[str, str | None] = Field(default_factory=dict)
    rows: int = 0
    context: dict[str, str] = Field(default_factory=dict)
    # Set when the value was stored as a calculation (measurement service).
    calculation_id: UUID | None = None
    period: tuple[date, date] | None = None
    data_realm: str | None = None
    provisional: bool = Field(
        default=False, description="The source may still revise numbers for this period."
    )
