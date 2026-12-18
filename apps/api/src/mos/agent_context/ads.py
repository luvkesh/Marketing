"""Read-only paid media tools for the paid media agent (backlog 7.4.4; catalogue names in
``mos.agents.catalog``): the brand's campaigns, what each spent day by day, a KPI over its
last days and as many before (computed by measurement from the registry, never by the
model), its decisions with their expected and observed outcomes, and the budgets that bind
the brand with today's use.

Every answer is JSON in a labelled context item and records the refs it showed
(``ad_campaign:<id>``, ``spend:<id>``, ``observation:<id>``), so the output checks refuse a
proposal resting on anything the agent did not read. Nothing here writes, and nothing here
reaches an integration's credentials: rows are read from the tables directly, under the
caller's tenant session, for the run's brand only.
"""

import json
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from mos.ads.models import AdCampaign, AdDecision
from mos.agents.context import ContextItem, render
from mos.agents.tools import AgentTool, ToolAnswer, ToolContext
from mos.budget import service as budgets
from mos.budget import spend as spend_ledger
from mos.budget import usage
from mos.integrations.models import IntegrationAccount
from mos.measurement import ads as ad_numbers
from mos.measurement.values import MetricValue

NOTHING: Final = "Nothing found."
NO_CAMPAIGN: Final = "No campaign with that id for this brand."
MAX_CAMPAIGNS: Final = 50
MAX_DAYS: Final = 28


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(_Args):
    pass


class CampaignArgs(_Args):
    campaign_id: UUID


class KpiArgs(_Args):
    campaign_id: UUID
    kpi_key: str = Field(min_length=1, max_length=80)
    days: int = Field(default=7, ge=1, le=MAX_DAYS)


def _brand(tc: ToolContext) -> UUID:
    if tc.brand_id is None:
        raise ValueError("brand tools need a brand")
    return tc.brand_id


def _item(title: str, body: Any, ref: str | None = None) -> str:
    text = json.dumps(body, ensure_ascii=False, default=str)
    return render([ContextItem("performance_history", "confirmed", title, text, ref)])


async def _campaign(tc: ToolContext, campaign_id: UUID) -> AdCampaign | None:
    c = await tc.session.get(AdCampaign, campaign_id)
    return c if c is not None and c.brand_id == _brand(tc) else None


def _today(c: AdCampaign) -> Any:
    return datetime.now(UTC).astimezone(ZoneInfo(c.time_zone)).date()


async def _campaigns(tc: ToolContext, args: NoArgs) -> str | ToolAnswer:
    rows = list(
        await tc.session.scalars(
            select(AdCampaign)
            .where(AdCampaign.brand_id == _brand(tc), AdCampaign.status != "cancelled")
            .order_by(AdCampaign.created_at.desc(), AdCampaign.id.desc())
            .limit(MAX_CAMPAIGNS)
        )
    )
    if not rows:
        return NOTHING
    body = [
        {
            "campaign_id": str(c.id),
            "ref": f"ad_campaign:{c.id}",
            "name": c.name,
            "channel": c.channel,
            "objective": c.objective,
            "status": c.status,
            "kpi_key": c.kpi_key,
            "budget_kind": c.budget_kind,
            "budget_minor": c.budget_minor,
            "currency": c.currency,
            "first_day": c.first_day.isoformat(),
            "last_day": c.last_day.isoformat(),
            "learning_until": c.learning_until.isoformat() if c.learning_until else None,
            "data_realm": c.data_realm,
        }
        for c in rows
    ]
    refs = tuple(f"ad_campaign:{c.id}" for c in rows)
    return ToolAnswer(_item("paid campaigns", body), refs)


async def _spend(tc: ToolContext, args: CampaignArgs) -> str | ToolAnswer:
    c = await _campaign(tc, args.campaign_id)
    if c is None:
        return NO_CAMPAIGN
    if c.platform_ref is None:
        return "The campaign has not launched: nothing was spent."
    rows = await spend_ledger.of_campaign(tc.session, c.integration_account_id, c.platform_ref)
    if not rows:
        return "The platform reported no spend for this campaign yet (missing, not zero)."
    body = {
        "campaign_id": str(c.id),
        "currency": c.currency,
        "data_realm": c.data_realm,
        "note": "Amounts are minor units. A day not listed was not read: missing, not zero.",
        "days": [
            {
                "ref": f"spend:{r.id}",
                "day": r.day.isoformat(),
                "amount_minor": r.amount_minor,
                "kind": r.kind,
            }
            for r in rows
        ],
    }
    refs = tuple(f"spend:{r.id}" for r in rows)
    return ToolAnswer(_item(f"spend of {c.name}", body), refs)


def _value(v: ad_numbers.CampaignValue) -> dict[str, Any]:
    m: MetricValue = v.value
    return {
        "status": m.status,
        "value": m.value,
        "unit": m.unit,
        "classification": m.classification,
        "provisional": m.provisional,
        "reason": m.reason,
        "first_day": m.period[0].isoformat() if m.period else None,
        "last_day": m.period[1].isoformat() if m.period else None,
        "days_reported": v.days_reported,
        "days": v.days,
        "observations": [f"observation:{i}" for i in v.observation_ids],
    }


async def _kpi(tc: ToolContext, args: KpiArgs) -> str | ToolAnswer:
    c = await _campaign(tc, args.campaign_id)
    if c is None:
        return NO_CAMPAIGN
    if args.kpi_key not in ad_numbers.campaign_kpis():
        known = ", ".join(ad_numbers.campaign_kpis())
        return f"A campaign's numbers give only these KPIs: {known}."
    account = await tc.session.get(IntegrationAccount, c.integration_account_id)
    if c.platform_ref is None or account is None or account.data_source_id is None:
        return "The campaign has no numbers yet: it has not launched or its account is not read."
    today = _today(c)
    last = min(today - timedelta(days=1), c.last_day)
    first = max(last - timedelta(days=args.days - 1), c.first_day)
    if last < first:
        return "The campaign has no complete day yet."
    common: dict[str, Any] = {
        "data_source_id": account.data_source_id,
        "campaign_ref": c.platform_ref,
        "kpi_key": args.kpi_key,
        "today": today,
    }
    recent = await ad_numbers.campaign_kpi(tc.session, c.brand_id, first=first, last=last, **common)
    body: dict[str, Any] = {
        "campaign_id": str(c.id),
        "kpi_key": args.kpi_key,
        "data_realm": c.data_realm,
        "recent": _value(recent),
        "before": None,
    }
    used = list(recent.observation_ids)
    end_before = first - timedelta(days=1)
    start_before = max(end_before - timedelta(days=(last - first).days), c.first_day)
    if start_before <= end_before:
        before = await ad_numbers.campaign_kpi(
            tc.session, c.brand_id, first=start_before, last=end_before, **common
        )
        body["before"] = _value(before)
        used += before.observation_ids
    refs = tuple(dict.fromkeys(f"observation:{i}" for i in used))
    return ToolAnswer(_item(f"{args.kpi_key} of {c.name}", body), refs)


async def _decisions(tc: ToolContext, args: CampaignArgs) -> str | ToolAnswer:
    c = await _campaign(tc, args.campaign_id)
    if c is None:
        return NO_CAMPAIGN
    rows = list(
        await tc.session.scalars(
            select(AdDecision)
            .where(AdDecision.ad_campaign_id == c.id)
            .order_by(AdDecision.created_at, AdDecision.id)
        )
    )
    refs: list[str] = []
    body = []
    for d in rows:
        observed = d.observed_outcome
        if observed is not None:
            for side in ("after", "before"):
                part = observed.get(side) or {}
                refs += [f"observation:{i}" for i in part.get("observation_ids", [])]
        body.append(
            {
                "kind": d.kind,
                "status": d.status,
                "change": d.change,
                "rationale": d.rationale,
                "proposed_by": d.proposed_by_type,
                "expected_outcome": d.expected_outcome,
                "observed_outcome": observed,
                "reason": d.reason,
                "executed_at": d.executed_at.isoformat() if d.executed_at else None,
            }
        )
    if not body:
        return NOTHING
    answer = _item(f"decisions about {c.name}", body)
    return ToolAnswer(answer, tuple(dict.fromkeys(refs)))


async def _budgets(tc: ToolContext, args: NoArgs) -> str:
    rows = await budgets.listed(tc.session, tc.ctx, brand_id=_brand(tc))
    if not rows:
        return NOTHING
    found = await usage.current(tc.session, rows)
    body = []
    for b in rows:
        use = found.get(b.id)
        body.append(
            {
                "name": b.name,
                "scope": "brand" if b.brand_id else "organization",
                "channel": b.channel,
                "period": b.period,
                "hard": b.hard,
                "currency": b.currency,
                "limit_minor": b.limit_minor,
                "window_first_day": use.window.start.isoformat() if use else None,
                "window_last_day": (use.window.end - timedelta(days=1)).isoformat()
                if use
                else None,
                "used_minor": use.used_minor if use else None,
                "remaining_minor": use.remaining_minor if use else None,
            }
        )
    return _item("budgets", body)


def tools() -> dict[str, AgentTool]:
    return {
        "ads.campaigns.read": AgentTool("ads.campaigns.read", NoArgs, _campaigns),
        "ads.spend.read": AgentTool("ads.spend.read", CampaignArgs, _spend),
        "ads.kpi.read": AgentTool("ads.kpi.read", KpiArgs, _kpi),
        "ads.decisions.read": AgentTool("ads.decisions.read", CampaignArgs, _decisions),
        "budgets.read": AgentTool("budgets.read", NoArgs, _budgets),
    }
