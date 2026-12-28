"""The price list (OD-03): what the plans, credit packs and actions cost, read from a
versioned file like the model price tables. Money is integer minor units of the list's
currency. This module only reads and checks the list; nothing here charges anybody.

``sync`` puts the list's plans into the plan catalogue under ``<plan>_v<version>`` with the
limits the app enforces today (people, brands, posts and AI spend a month). A plan never
changes, so syncing again adds only what is missing.
"""

from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from mos.plans import service
from mos.plans.models import Plan

PRICE_LIST_DIR = Path(__file__).parent
# The newest version prices new work; every version's plans stay in the catalogue, so an
# organization on a plan from an older version keeps it.
PRICE_LIST_FILE = PRICE_LIST_DIR / "price_list.v2.yaml"
MONTHS_PER_YEAR = 12
BASIS_POINTS = 10_000

Action = Literal[
    "post",
    "channel_version",
    "image",
    "image_fast",
    "image_best",
    "report",
    "reply",
    "assistant_question",
    "video_5s_540p",
    "video_5s_720p",
    "video_5s_kling",
    "clip_find_minute",
    "clip_cut",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# What a plan may hold back (backlog 9.2.5); everything else is in every plan. ``autopilot``
# is the plan's own switch.
Feature = Literal["campaigns", "ads", "insights", "team_tools"]


class PlanPrice(_Strict):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,30}$")
    name: str = Field(min_length=2, max_length=80)
    price_month_minor: StrictInt = Field(ge=0)
    credits_month: StrictInt = Field(ge=0)
    autopilot: bool
    features: tuple[Feature, ...] = ()
    seats: StrictInt = Field(ge=1)
    brands: StrictInt = Field(ge=1)
    posts_month: StrictInt = Field(ge=0)
    # Safety cap in the model price tables' currency (USD cents), not what the customer pays.
    ai_spend_month_cents: StrictInt = Field(ge=0)


class Pack(_Strict):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,30}$")
    price_minor: StrictInt = Field(ge=1)
    credits: StrictInt = Field(ge=1)


class Trial(_Strict):
    plan: str
    days: StrictInt = Field(ge=1)
    credits: StrictInt = Field(ge=0)
    video: bool


class PriceList(_Strict):
    version: StrictInt = Field(ge=1)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    approved_on: str
    gst_basis_points: StrictInt = Field(ge=0, le=BASIS_POINTS)
    yearly_months_charged: StrictInt = Field(ge=1, le=MONTHS_PER_YEAR)
    plans: tuple[PlanPrice, ...] = Field(min_length=1)
    packs: tuple[Pack, ...] = Field(min_length=1)
    pack_valid_months: StrictInt = Field(ge=1)
    subscriber_pack_bonus_basis_points: StrictInt = Field(ge=0, le=BASIS_POINTS)
    actions: dict[Action, StrictInt]
    trial: Trial

    @model_validator(mode="after")
    def _consistent(self) -> "PriceList":
        keys = [p.key for p in self.plans]
        if len(set(keys)) != len(keys) or len({p.key for p in self.packs}) != len(self.packs):
            raise ValueError("plan and pack keys must be unique")
        if self.trial.plan not in keys:
            raise ValueError("the trial names a plan that is not in the list")
        if any(credits < 1 for credits in self.actions.values()):
            raise ValueError("every action costs at least one credit")
        return self

    def plan(self, key: str) -> PlanPrice:
        return next(p for p in self.plans if p.key == key)

    def catalogue_key(self, plan: PlanPrice) -> str:
        """The plan's key in the catalogue: a new list version is a new plan."""
        return f"{plan.key}_v{self.version}"

    def yearly_minor(self, plan: PlanPrice) -> int:
        return plan.price_month_minor * self.yearly_months_charged

    def with_gst(self, minor: int) -> int:
        """``minor`` with GST added, rounded half up to a whole minor unit."""
        return minor + (minor * self.gst_basis_points + BASIS_POINTS // 2) // BASIS_POINTS

    def pack_credits(self, pack: Pack, *, subscriber: bool) -> int:
        """Credits a pack gives; a subscriber's bonus is rounded down to a whole credit."""
        bonus = self.subscriber_pack_bonus_basis_points if subscriber else 0
        return pack.credits + pack.credits * bonus // BASIS_POINTS


@cache
def load(path: Path = PRICE_LIST_FILE) -> PriceList:
    return PriceList.model_validate(yaml.safe_load(path.read_text()))


def every() -> tuple[PriceList, ...]:
    """Every published version, newest first (a plan keeps the version it was made from)."""
    lists = [load(p) for p in PRICE_LIST_DIR.glob("price_list.v*.yaml")]
    return tuple(sorted(lists, key=lambda p: p.version, reverse=True))


@dataclass(frozen=True)
class Synced:
    added: list[str]
    present: list[str]


def listed(catalogue_key: str) -> tuple[PriceList, PlanPrice] | None:
    """The published price list and plan a catalogue key (``growth_v2``) comes from, if any."""
    for prices in every():
        for plan in prices.plans:
            if prices.catalogue_key(plan) == catalogue_key:
                return prices, plan
    return None


async def add_listed(session: AsyncSession, catalogue_key: str, *, admin: str) -> bool:
    """Add one price-list plan to the catalogue, as ``sync`` does, when it is missing: the
    back office can then set a plan a business asked for before ``plans-sync`` was run.
    False when the key is in no published price list or the plan is there already."""
    found = listed(catalogue_key)
    if found is None or await session.get(Plan, catalogue_key) is not None:
        return False
    await sync_one(session, found[0], found[1], admin=admin)
    return True


async def sync_one(
    session: AsyncSession, prices: PriceList, plan: PlanPrice, *, admin: str
) -> None:
    await service.create_plan(
        session,
        key=prices.catalogue_key(plan),
        name=plan.name,
        seats=plan.seats,
        brands=plan.brands,
        ai_spend_month_minor=plan.ai_spend_month_cents,
        posts_month=plan.posts_month,
        admin=admin,
    )


async def sync(session: AsyncSession, *, admin: str, prices: PriceList | None = None) -> Synced:
    """Add the price list's plans that the catalogue lacks. A plan already there is left as
    it is, even if the list now says otherwise: a changed plan needs a new list version.
    Without ``prices``, every published version's plans."""
    lists = (prices,) if prices is not None else every()
    added: list[str] = []
    present: list[str] = []
    for prices, plan in ((p, plan) for p in lists for plan in p.plans):
        key = prices.catalogue_key(plan)
        if await session.get(Plan, key) is not None:
            present.append(key)
            continue
        await sync_one(session, prices, plan, admin=admin)
        added.append(key)
    return Synced(added, present)
