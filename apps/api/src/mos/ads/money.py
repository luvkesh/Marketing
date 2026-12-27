"""Money per campaign (money comparisons), method ``campaign_money@1``: for each of the brand's
campaigns in one window, what its ads spent, the sales credited to it under one attribution
model, the return on that spend, and the profit after ad spend.

- **Ad spend**: the spend ledger's rows (``mos.budget.spend``) for the platform campaigns of
  the campaign's ads (``ad_campaign.platform_ref`` on its ad account). Spend of ads that
  belong to no campaign is one line of its own ("not in a campaign").
- **Sales credited** (``first_party_attributed_revenue@1``): the brand's own orders, after
  refunds, credited to the campaign by one attribution model from the visits tagged with
  its id (``mos.commerce.attribution.by_campaign``). When the model's report has orders, a
  campaign credited nothing got 0; when it has none the value is unavailable with why.
- **Return on ad spend** (``first_party_roas@1``): sales credited over ad spend.
- **Profit after ad spend** (``contribution_after_ad_spend@1``): the credited share of the
  orders' margin less ad spend, only when every credited order came with a margin and the
  spend is known. A campaign with launched ads but no spend recorded for them has unknown
  spend, so no profit (missing is not zero); a campaign with no launched ads spent nothing
  on ads. Other costs (AI, people, tools, fees) are not in it.

When the model cannot credit sales in the window (too few orders came with a visit, say),
the reason is the first of the notes (``CREDIT_BLOCKED``): campaigns that only had sales
are then not listed, and an empty list is not "no sales".

Amounts are per currency and never converted. Every value is a ``MetricValue`` from the
registry; missing is never zero.
"""

from dataclasses import dataclass, field
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads.models import AdCampaign
from mos.budget import spend as budget_spend
from mos.commerce import api as commerce
from mos.commerce.attribution import CampaignCredit, Model
from mos.commerce.commercial import Window
from mos.measurement.engine import InputRow, calculate, unavailable
from mos.measurement.registry import KpiDefinition, registry
from mos.measurement.values import MetricValue
from mos.planning.models import Campaign

METHOD: Final = "campaign_money@1"
NOT_IN_A_CAMPAIGN: Final = (
    "These ads belong to no campaign, so no sale is credited to them here; their sales are "
    "in the return on ad spend by channel."
)
NO_SPEND: Final = "No ad spend was recorded for its ads in these days."
NO_ADS: Final = "It has no launched ads, so it spent nothing on ads."
NO_ADS_NOTE: Final = "It has no launched ads: no ad spend is taken off."
CREDIT_BLOCKED: Final = "No sale can be credited to a campaign this way: "
NOTE: Final = (
    "Profit after ad spend is the share of your orders' margin credited to the campaign, "
    "less what its ads spent; AI, people, tools and message fees are not counted."
)


@dataclass
class Line:
    campaign_id: UUID | None
    name: str
    currency: str
    spend: MetricValue
    sales: MetricValue
    roas: MetricValue
    profit: MetricValue
    orders: int
    channels: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CampaignMoney:
    window: Window
    realm: str
    model: Model
    lookback_days: int
    lines: list[Line]
    notes: list[str]


def _kpi(key: str) -> KpiDefinition:
    kpi = registry().get(key, 1)
    assert kpi is not None  # noqa: S101 - shipped with the registry
    return kpi


def _finish(value: MetricValue, win: Window, realm: str, provisional: bool) -> MetricValue:
    value.period = (win.first, win.last)
    value.data_realm = realm
    value.provisional = provisional and value.status == "ok"
    return value


async def by_campaign(
    session: AsyncSession,
    brand_id: UUID,
    win: Window,
    *,
    model: Model = "last_touch",
    realm: Literal["live", "demo", "test"] = "live",
) -> CampaignMoney:
    ads = (
        await session.execute(
            select(
                AdCampaign.integration_account_id, AdCampaign.platform_ref, AdCampaign.campaign_id
            ).where(AdCampaign.brand_id == brand_id, AdCampaign.platform_ref.is_not(None))
        )
    ).all()
    owner = {(acct, ref): cid for acct, ref, cid in ads}
    # Campaigns with a launched ad: their spend is unknown, not zero, when none is recorded.
    advertised = {cid for _, _, cid in ads if cid is not None}
    spent = await budget_spend.by_platform_campaign(
        session, brand_id, win.first, win.last, realm=realm
    )
    report = await commerce.attribution_report(
        session, brand_id, win.start, win.end, model, realm=realm, refunds_before=win.refunds_before
    )
    credits = (
        await commerce.campaign_credit(
            session,
            brand_id,
            win.start,
            win.end,
            model,
            realm=realm,
            refunds_before=win.refunds_before,
        )
        if report.status == "ok"
        else []
    )

    # (campaign or None, currency) -> [confirmed, estimated], channels
    spend: dict[tuple[UUID | None, str], list[int]] = {}
    channels: dict[tuple[UUID | None, str], set[str]] = {}
    for s in spent:
        key = (owner.get((s.integration_account_id, s.campaign_ref)), s.currency)
        line = spend.setdefault(key, [0, 0])
        line[0] += s.confirmed_minor
        line[1] += s.estimated_minor
        channels.setdefault(key, set()).add(s.channel)
    credited: dict[tuple[UUID | None, str], CampaignCredit] = {
        (c.campaign_ref, c.currency): c for c in credits
    }

    ids = {k[0] for k in spend if k[0] is not None} | {k[0] for k in credited}
    names = (
        dict(
            (
                await session.execute(
                    select(Campaign.id, Campaign.name).where(
                        Campaign.brand_id == brand_id, Campaign.id.in_(ids)
                    )
                )
            ).all()
        )
        if ids
        else {}
    )
    unknown = {k for k in credited if k[0] not in names}

    context = {
        "window": win.label,
        "model": model,
        "attribution_model": model,
        "attribution_window": f"{report.lookback_days} days before each order",
        "method": METHOD,
    }
    lines: list[Line] = []
    for key in sorted(
        (spend.keys() | credited.keys()) - unknown,
        key=lambda k: (k[1], k[0] is None, names.get(k[0], "") if k[0] else "", str(k[0])),
    ):
        cid, currency = key
        paid = spend.get(key)
        got = credited.get(key)
        provisional = paid is not None and paid[1] > 0
        paid_minor = sum(paid) if paid is not None else None
        unknown_spend = paid_minor is None and cid in advertised
        if paid_minor is None:
            v_spend = unavailable(
                _kpi("ad_spend"), NO_SPEND if unknown_spend else NO_ADS, [], context
            )
        else:
            v_spend = calculate(
                _kpi("ad_spend"), [InputRow({"ad_spend": paid_minor}, currency=currency)], context
            )
        blocked: str | None = None
        if cid is None:
            blocked = NOT_IN_A_CAMPAIGN
        elif report.status != "ok":
            why = (report.reason or "No sales can be credited in these days.").rstrip(".")
            blocked = why[:1].upper() + why[1:] + "."
        if blocked is not None:
            v_sales = unavailable(_kpi("first_party_attributed_revenue"), blocked, [], context)
        else:
            v_sales = calculate(
                _kpi("first_party_attributed_revenue"),
                [
                    InputRow(
                        {"first_party_attributed_revenue": got.credited_minor if got else 0},
                        currency=currency,
                    )
                ],
                context,
            )
        if blocked is not None:
            v_roas = unavailable(_kpi("first_party_roas"), blocked, [], context)
        elif not paid_minor:
            v_roas = unavailable(
                _kpi("first_party_roas"),
                "Its ads spent nothing in these days, so there is nothing to divide by.",
                [],
                context,
            )
        else:
            v_roas = calculate(
                _kpi("first_party_roas"),
                [
                    InputRow(
                        {
                            "first_party_attributed_revenue": got.credited_minor if got else 0,
                            "ad_spend": paid_minor,
                        },
                        currency=currency,
                    )
                ],
                context,
            )
        if blocked is not None:
            v_profit = unavailable(_kpi("contribution_after_ad_spend"), blocked, [], context)
        elif got is not None and got.orders_without_margin:
            v_profit = unavailable(
                _kpi("contribution_after_ad_spend"),
                f"A margin is not given for every credited order "
                f"({got.orders - got.orders_without_margin} of {got.orders} have one).",
                [],
                context,
            )
        elif unknown_spend:
            v_profit = unavailable(_kpi("contribution_after_ad_spend"), NO_SPEND, [], context)
        else:
            v_profit = calculate(
                _kpi("contribution_after_ad_spend"),
                [
                    InputRow(
                        {
                            "order_margin": got.margin_minor if got else 0,
                            "ad_spend": paid_minor or 0,
                        },
                        currency=currency,
                    )
                ],
                context,
            )
            v_profit.notes.append(NOTE)
            if paid_minor is None:
                v_profit.notes.append(NO_ADS_NOTE)
        lines.append(
            Line(
                cid,
                names.get(cid, "") if cid else "",
                currency,
                _finish(v_spend, win, realm, provisional),
                _finish(v_sales, win, realm, False),
                _finish(v_roas, win, realm, provisional),
                _finish(v_profit, win, realm, provisional),
                got.orders if got else 0,
                sorted(channels.get(key, set())),
            )
        )
    notes = [NOTE]
    if report.status != "ok":
        why = (report.reason or "No sales can be credited in these days.").rstrip(".")
        notes.insert(0, f"{CREDIT_BLOCKED}{why[:1].lower()}{why[1:]}.")
    if unknown:
        notes.append(
            f"{len(unknown)} credited campaign{'s are' if len(unknown) != 1 else ' is'} no "
            "longer found and left out."
        )
    return CampaignMoney(win, realm, model, report.lookback_days, lines, notes)
