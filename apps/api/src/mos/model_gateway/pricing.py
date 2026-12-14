"""Exact model costs (COST_MODEL.md, ADR-018).

Prices are published per million tokens, and one call usually costs far less than one cent,
so costs are integer *nanos*: billionths of the currency's major unit (1 USD = 10^9 nanos,
1 US cent = 10^7). A price of $0.01 per million tokens is exactly 10 nanos per token, so every
published price converts to whole nanos per token and a call's cost is an exact integer.
Reports convert to minor units once, when they total.
"""

from dataclasses import dataclass
from decimal import Decimal
from functools import cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from mos.model_gateway.types import Route, Usage

PRICES_FILE = Path(__file__).parent / "prices.v2.yaml"
NANOS_PER_MAJOR = 10**9
TOKENS_PER_PRICE_UNIT = 10**6


class _RatesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input: Decimal = Field(ge=0)
    cache_write_5m: Decimal = Field(ge=0)
    cache_write_1h: Decimal = Field(ge=0)
    cache_read: Decimal = Field(ge=0)
    output: Decimal = Field(ge=0)


class _ModelIn(_RatesIn):
    provider: str
    model: str
    # Where this model's prices come from, when not the table's own source.
    source: str | None = None
    read_on: str | None = None
    long_prompt_threshold: int | None = Field(default=None, ge=1)
    long_prompt: _RatesIn | None = None


class _TableIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    source: str
    read_on: str
    models: list[_ModelIn]


@dataclass(frozen=True)
class Rates:
    """Nanos per token."""

    input: int
    cache_write_5m: int
    cache_write_1h: int
    cache_read: int
    output: int

    def cost(self, usage: Usage) -> int:
        return (
            usage.input_tokens * self.input
            + usage.cache_write_5m_tokens * self.cache_write_5m
            + usage.cache_write_1h_tokens * self.cache_write_1h
            + usage.cache_read_tokens * self.cache_read
            + usage.output_tokens * self.output
        )


@dataclass(frozen=True)
class ModelPrice:
    standard: Rates
    long_prompt_threshold: int | None = None
    long_prompt: Rates | None = None

    def cost(self, usage: Usage) -> int:
        """Cost of one call in nanos. A prompt over the threshold pays the long-prompt rates
        for every token of that call."""
        if (
            self.long_prompt is not None
            and self.long_prompt_threshold is not None
            and usage.prompt_tokens > self.long_prompt_threshold
        ):
            return self.long_prompt.cost(usage)
        return self.standard.cost(usage)

    def max_output(self, prompt_tokens: int, budget_nanos: int, cap: int) -> int:
        """The most output tokens, at most ``cap``, that a prompt of ``prompt_tokens`` can
        produce without costing more than ``budget_nanos``; -1 when the prompt alone costs
        more. Cost only grows with output tokens, so a binary search is exact."""
        if self.cost(Usage(input_tokens=prompt_tokens)) > budget_nanos:
            return -1
        low, high = 0, cap
        while low < high:
            mid = (low + high + 1) // 2
            if self.cost(Usage(input_tokens=prompt_tokens, output_tokens=mid)) <= budget_nanos:
                low = mid
            else:
                high = mid - 1
        return low


@dataclass(frozen=True)
class PriceTable:
    version: int
    currency: str
    prices: dict[tuple[str, str], ModelPrice]

    def price(self, provider: str, model: str) -> ModelPrice | None:
        return self.prices.get((provider, model))

    def require_routes(self, routes: set[Route]) -> None:
        """Every route must be priced: a call whose cost cannot be recorded is not made."""
        missing = sorted(
            f"{r.provider}/{r.model}" for r in routes if self.price(r.provider, r.model) is None
        )
        if missing:
            raise ValueError(f"no price for {', '.join(missing)}")


def _nanos_per_token(per_million: Decimal) -> int:
    nanos = per_million * NANOS_PER_MAJOR / TOKENS_PER_PRICE_UNIT
    if nanos != nanos.to_integral_value():
        raise ValueError(f"price {per_million} per million tokens is not a whole number of nanos")
    return int(nanos)


def _rates(r: _RatesIn) -> Rates:
    return Rates(
        _nanos_per_token(r.input),
        _nanos_per_token(r.cache_write_5m),
        _nanos_per_token(r.cache_write_1h),
        _nanos_per_token(r.cache_read),
        _nanos_per_token(r.output),
    )


def parse(data: object) -> PriceTable:
    table = _TableIn.model_validate(data)
    prices: dict[tuple[str, str], ModelPrice] = {}
    for m in table.models:
        key = (m.provider, m.model)
        if key in prices:
            raise ValueError(f"{m.provider}/{m.model} is priced twice")
        if (m.long_prompt is None) != (m.long_prompt_threshold is None):
            raise ValueError(f"{m.provider}/{m.model}: long_prompt needs a threshold and rates")
        prices[key] = ModelPrice(
            _rates(m),
            m.long_prompt_threshold,
            _rates(m.long_prompt) if m.long_prompt is not None else None,
        )
    return PriceTable(table.version, table.currency, prices)


@cache
def standard_prices() -> PriceTable:
    return parse(yaml.safe_load(PRICES_FILE.read_text()))
