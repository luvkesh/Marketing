"""The price list (OD-03, approved 2026-12-19): the file holds the approved prices, its
arithmetic is whole minor units, and syncing puts its plans into the catalogue once."""

from itertools import pairwise
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.plans import price_list
from mos.plans.models import Plan

ADMIN = "price-list-operator"


def test_the_list_holds_the_approved_prices() -> None:
    prices = price_list.load()
    assert (prices.version, prices.currency, prices.approved_on) == (2, "INR", "2026-12-22")
    assert {
        p.key: (p.price_month_minor, p.credits_month, p.brands, p.seats, p.posts_month)
        for p in prices.plans
    } == {
        "payg": (0, 0, 1, 1, 15),
        "starter": (199_900, 2_000, 1, 2, 30),
        "growth": (599_900, 6_500, 3, 5, 100),
        "scale": (1_499_900, 18_000, 10, 15, 300),
    }
    assert [p.key for p in prices.plans if not p.autopilot] == ["payg"]
    assert {p.key: (p.price_minor, p.credits) for p in prices.packs} == {
        "small": (99_900, 1_000),
        "medium": (249_900, 2_750),
        "large": (499_900, 6_000),
    }
    assert prices.actions == {
        "post": 60,
        "channel_version": 15,
        "image_fast": 10,
        "image": 20,
        "image_best": 35,
        "report": 60,
        "reply": 12,
        "assistant_question": 10,
        "video_5s_540p": 700,
        "video_5s_720p": 1_400,
        "video_5s_kling": 150,
        "clip_find_minute": 5,
        "clip_cut": 25,
    }
    trial = prices.trial
    assert (trial.plan, trial.days, trial.credits, trial.video) == ("growth", 14, 500, False)


def test_yearly_gst_and_pack_arithmetic_stay_whole() -> None:
    prices = price_list.load()
    assert [prices.yearly_minor(p) for p in prices.plans] == [0, 1_999_000, 5_999_000, 14_999_000]
    # 18% of 1,999.00 is 359.82.
    assert prices.with_gst(199_900) == 235_882
    # Half a minor unit rounds up: 18% of 0.25 is 0.045.
    assert prices.with_gst(25) == 30
    medium = next(p for p in prices.packs if p.key == "medium")
    assert prices.pack_credits(medium, subscriber=False) == 2_750
    assert prices.pack_credits(medium, subscriber=True) == 3_025


def test_a_pack_never_costs_more_a_credit_than_a_smaller_one() -> None:
    packs = sorted(price_list.load().packs, key=lambda p: p.credits)
    for small, large in pairwise(packs):
        # price/credits compared without division.
        assert large.price_minor * small.credits <= small.price_minor * large.credits


def test_a_broken_list_is_refused(tmp_path: Path) -> None:
    text = price_list.PRICE_LIST_FILE.read_text()
    for broken in (
        text.replace("plan: growth", "plan: platinum"),
        text.replace("reply: 12", "reply: 0"),
        text.replace("price_month_minor: 199900", "price_month_minor: 1999.00"),
        text.replace("  image: 20\n", "  image: 20\n  hologram: 5\n"),
    ):
        assert broken != text
        path = tmp_path / "price_list.yaml"
        path.write_text(broken)
        price_list.load.cache_clear()
        with pytest.raises(ValidationError):
            price_list.load(path)
    price_list.load.cache_clear()


@pytest.mark.integration
async def test_sync_adds_the_plans_once(
    platform_maker: async_sessionmaker[AsyncSession],
) -> None:
    prices = price_list.load().model_copy(update={"version": 900_001})
    async with platform_maker() as session, session.begin():
        first = await price_list.sync(session, admin=ADMIN, prices=prices)
    keys = ["payg_v900001", "starter_v900001", "growth_v900001", "scale_v900001"]
    assert (first.added, first.present) == (keys, [])
    async with platform_maker() as session, session.begin():
        again = await price_list.sync(session, admin=ADMIN, prices=prices)
        growth = await session.get(Plan, "growth_v900001")
    assert (again.added, again.present) == ([], keys)
    assert growth is not None
    assert (growth.name, growth.seats, growth.brands, growth.posts_month) == ("Growth", 5, 3, 100)
    assert (growth.ai_spend_month_minor, growth.ai_currency) == (3_500, "USD")
    assert growth.created_by == ADMIN
