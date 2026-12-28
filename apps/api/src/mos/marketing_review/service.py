"""The weekly marketing review in code (backlog H.5.1, H.5.2), method ``review@1``.

Facts, last whole week (Monday to Sunday in the brand's time zone) against the week before,
each a ``MetricValue``:

- the KPIs the brand's active objectives target (else ``DEFAULT_KPIS``), each computed by
  measurement for both weeks, with the change in percent when both have a value and the week
  before is not zero (else unavailable with the reason: missing is not zero);
- ad spend per currency from the spend ledger, and first-party orders and their value after
  refunds per currency; a week with no row is unavailable, not zero, because nothing says
  the brand had none rather than that nothing was sent (when neither week has a row, both
  are unavailable in the brand's currency, never left out); spend with days the platform
  still estimates is provisional;
- the best and the weakest post published in the last two weeks, by impressions;
- the approvals waiting, open booking checkouts and new ideas, counted now.

Actions, at most three, each from a fact and with where to act (a page of the app):
decide waiting approvals (soonest expiry first), look into a KPI that fell by a quarter or
more, plan the best-scored new idea, turn booking follow-ups back on when the sender paused
them, and recover open checkouts when there is no rule. They are ranked by urgency, then by
how much is at stake. An action whose fact is missing is never listed.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any, Final, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.budget.models import SpendRecord
from mos.commerce.models import Checkout, CustomerOrder, counted
from mos.core.db import OrgContext
from mos.core.errors import not_found
from mos.core.money import exponent
from mos.customers.groups import brand_zone
from mos.governance.models import Approval
from mos.integrations.models import IntegrationAccount
from mos.marketing_review.models import MarketingReview
from mos.measurement import comparison
from mos.measurement import posts as post_numbers
from mos.measurement import service as measurement
from mos.measurement.registry import registry
from mos.measurement.values import Classification, MetricValue
from mos.objectives import service as objectives
from mos.objectives.models import BusinessObjective
from mos.opportunities.models import ContentOpportunity
from mos.plans import features
from mos.publishing.models import Publication
from mos.recovery.models import RecoveryRule
from mos.tenancy.models import Brand, Organization

METHOD: Final = "review@1"
DEFAULT_KPIS: Final = ("impressions", "er_impressions", "engaged_sessions")
# A KPI that moved the wrong way by this much (percent) is worth a look.
DROP_PCT: Final = Decimal(-25)
MAX_POSTS: Final = 50
MADE: Final = "marketing_review.made"
REMADE: Final = "marketing_review.remade"
# What ``make`` did: made the review now, made it again because its numbers changed (late
# data), or kept it as it was.
Outcome = Literal["made", "remade", "kept"]
# Booking follow-ups have no page of their own yet (backlog H.3.4); orders are in Sales.
RECOVERY_PAGE: Final = "sales"


@dataclass(frozen=True)
class Week:
    """A run of whole days, ``start`` to ``end`` included: a week here, one day for the
    morning page (``mos.marketing_review.daily``)."""

    start: date
    end: date

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    @property
    def before(self) -> "Week":
        """The run of the same length just before it."""
        shift = timedelta(days=self.days)
        return Week(self.start - shift, self.end - shift)


def last_week(today: date) -> Week:
    """The last whole Monday-to-Sunday week before ``today``."""
    monday = today - timedelta(days=today.weekday())
    return Week(monday - timedelta(days=7), monday - timedelta(days=1))


def _bounds(week: Week, zone: ZoneInfo) -> tuple[datetime, datetime]:
    start = datetime.combine(week.start, time(0), zone)
    return start, datetime.combine(week.end + timedelta(days=1), time(0), zone)


def _mv(
    kpi: str,
    value: Decimal | int | None,
    unit: str,
    week: Week,
    realm: str,
    *,
    classification: Classification = "measured",
    currency: str | None = None,
    reason: str | None = None,
    context: dict[str, str] | None = None,
    provisional: bool = False,
    notes: list[str] | None = None,
) -> dict[str, Any]:
    if value is None:
        out = MetricValue(
            kpi=kpi,
            version=1,
            status="unavailable",
            value=None,
            unit=unit,
            currency=currency,
            classification="unavailable",
            reason=reason,
            context=context or {},
            period=(week.start, week.end),
            data_realm=realm,
        )
    else:
        out = MetricValue(
            kpi=kpi,
            version=1,
            status="ok",
            value=str(value),
            unit=unit,
            currency=currency,
            classification=classification,
            notes=notes or [],
            context=context or {},
            period=(week.start, week.end),
            data_realm=realm,
            provisional=provisional,
        )
    return out.model_dump(mode="json")


def change_pct(
    now: dict[str, Any], before: dict[str, Any], span: str = "week"
) -> tuple[Decimal | None, str | None]:
    """The change in percent, one decimal, or why there is none. A KPI's change is worked
    out from its values before rounding (``comparison.unrounded``). ``span`` names the
    period in the reason ("a week has no value")."""
    if now["status"] != "ok" or before["status"] != "ok":
        return None, f"a {span} has no value"
    old, new = _exact(before), _exact(now)
    if old == 0:
        return None, f"the {span} before was zero"
    pct = ((new - old) * 100 / old).quantize(Decimal("0.1"), ROUND_HALF_EVEN)
    return pct, None


def _exact(value: dict[str, Any]) -> Decimal:
    if "kpi" not in value:  # a bare value, not a whole envelope
        return Decimal(value["value"])
    return comparison.unrounded(MetricValue.model_validate(value))


# --- facts --------------------------------------------------------------------------------------


async def _kpis(session: AsyncSession, brand_id: UUID) -> list[str]:
    ids = list(
        await session.scalars(
            select(BusinessObjective.id).where(
                BusinessObjective.brand_id == brand_id, BusinessObjective.status == "active"
            )
        )
    )
    targets = await objectives.targets_for(session, ids)
    wanted = sorted({t.kpi_key for found in targets.values() for t in found}) or list(DEFAULT_KPIS)
    return [k for k in wanted if k in registry()]


async def _kpi_facts(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, week: Week, realm: str
) -> list[dict[str, Any]]:
    out = []
    for key in await _kpis(session, brand_id):
        values = []
        for w in (week, week.before):
            _, value = await measurement.calculate_kpi(
                session,
                ctx,
                brand_id,
                kpi_key=key,
                period_start=w.start,
                period_end=w.end,
                realm=realm,
            )
            values.append(value.model_dump(mode="json"))
        pct, why = change_pct(values[0], values[1])
        kpi = registry().get(key)
        assert kpi is not None  # noqa: S101 (filtered to registry keys)
        out.append(
            {
                "key": f"kpi:{key}",
                "kind": "kpi",
                "label": kpi.name,
                "higher_is_better": kpi.direction == "higher_is_better",
                "this_week": values[0],
                "week_before": values[1],
                "change": _mv(
                    f"{key}_change",
                    pct,
                    "percent",
                    week,
                    realm,
                    classification="calculated",
                    reason=why,
                ),
            }
        )
    return out


ESTIMATE_NOTE: Final = "Some days are still the platform's estimate, so this may still change."


async def _money_facts(
    session: AsyncSession,
    brand_id: UUID,
    week: Week,
    zone: ZoneInfo,
    realm: str,
    currency: str,
    *,
    labels: tuple[str, str] = ("this_week", "week_before"),
    span: str = "week",
) -> list[dict[str, Any]]:
    """``currency`` is the organization's: the one shown, unavailable, when neither week
    has rows. ``labels`` name the period and the one before in each fact, ``span`` says
    what the period is in a reason ("no spend was reported for this week")."""
    out = []
    periods = tuple(zip(labels, (week, week.before), strict=True))
    spend: dict[str, dict[str, tuple[int, int]]] = {}
    for label, w in periods:
        rows = await session.execute(
            select(
                SpendRecord.currency,
                func.sum(SpendRecord.amount_minor),
                func.count().filter(SpendRecord.kind != "confirmed"),
            )
            .where(
                SpendRecord.brand_id == brand_id,
                SpendRecord.data_realm == realm,
                SpendRecord.day >= w.start,
                SpendRecord.day <= w.end,
            )
            .group_by(SpendRecord.currency)
        )
        for cur, amount, estimated in rows:
            spend.setdefault(str(cur), {})[label] = (int(amount), int(estimated))
    for cur in sorted(spend) or [currency]:
        parts = {}
        for label, w in periods:
            found = spend.get(cur, {}).get(label)
            parts[label] = _mv(
                "ad_spend",
                None if found is None else Decimal(found[0]).scaleb(-exponent(cur)),
                "currency",
                w,
                realm,
                currency=cur,
                reason=f"no spend was reported for this {span}",
                provisional=found is not None and found[1] > 0,
                notes=[ESTIMATE_NOTE] if found is not None and found[1] > 0 else None,
            )
        pct, why = change_pct(parts[labels[0]], parts[labels[1]], span)
        provisional = any(p["provisional"] for p in parts.values())
        out.append(
            {
                "key": f"spend:{cur}",
                "kind": "spend",
                "label": f"Ad spend ({cur})",
                **parts,
                "change": _mv(
                    "ad_spend_change",
                    pct,
                    "percent",
                    week,
                    realm,
                    classification="calculated",
                    reason=why,
                    provisional=provisional,
                    notes=[ESTIMATE_NOTE] if provisional and pct is not None else None,
                ),
            }
        )
    orders: dict[str, dict[str, tuple[int, int]]] = {}
    for label, w in periods:
        start, end = _bounds(w, zone)
        order_rows = await session.execute(
            select(
                CustomerOrder.currency,
                func.count(),
                func.sum(CustomerOrder.value_minor - CustomerOrder.refunded_minor),
            )
            .where(
                CustomerOrder.brand_id == brand_id,
                CustomerOrder.data_realm == realm,
                CustomerOrder.ordered_at >= start,
                CustomerOrder.ordered_at < end,
                counted(),
            )
            .group_by(CustomerOrder.currency)
        )
        for cur, n, value in order_rows:
            orders.setdefault(str(cur), {})[label] = (int(n), int(value))
    for cur in sorted(orders) or [currency]:
        counts, values = {}, {}
        for label, w in periods:
            sold = orders.get(cur, {}).get(label)
            why = f"no order was received for this {span}"
            counts[label] = _mv(
                "orders", None if sold is None else sold[0], "count", w, realm, reason=why
            )
            values[label] = _mv(
                "order_value",
                None if sold is None else Decimal(sold[1]).scaleb(-exponent(cur)),
                "currency",
                w,
                realm,
                currency=cur,
                reason=why,
            )
        pct, why_pct = change_pct(values[labels[0]], values[labels[1]], span)
        fact: dict[str, Any] = {
            "key": f"orders:{cur}",
            "kind": "orders",
            "label": f"Orders ({cur})",
            "higher_is_better": True,
            **counts,
            f"value_{labels[0]}": values[labels[0]],
            f"value_{labels[1]}": values[labels[1]],
            "change": _mv(
                "order_value_change",
                pct,
                "percent",
                week,
                realm,
                classification="calculated",
                reason=why_pct,
            ),
        }
        out.append(fact)
    return out


async def _post_facts(
    session: AsyncSession, brand_id: UUID, week: Week, zone: ZoneInfo, realm: str, today: date
) -> list[dict[str, Any]]:
    start, end = _bounds(week.before, zone)[0], _bounds(week, zone)[1]
    posts = (
        await session.scalars(
            select(Publication)
            .where(
                Publication.brand_id == brand_id,
                Publication.data_realm == realm,
                Publication.status == "published",
                Publication.published_at >= start,
                Publication.published_at < end,
            )
            .order_by(Publication.published_at.desc(), Publication.id)
            .limit(MAX_POSTS)
        )
    ).all()
    scored: list[tuple[Decimal, Publication, dict[str, Any]]] = []
    for post in posts:
        account = (
            None
            if post.integration_account_id is None or post.external_id is None
            else await session.get(IntegrationAccount, post.integration_account_id)
        )
        if account is None or account.data_source_id is None or post.external_id is None:
            continue
        found = await post_numbers.post_metrics(
            session,
            brand_id,
            data_source_id=account.data_source_id,
            post_ref=post.external_id,
            today=today,
        )
        impressions = next((v for v in found.values if v.kpi == "impressions"), None)
        if impressions is not None and impressions.status == "ok" and impressions.value:
            scored.append((Decimal(impressions.value), post, impressions.model_dump(mode="json")))
    if not scored:
        return []
    scored.sort(key=lambda s: (s[0], str(s[1].id)))
    picks = [("best_post", "Best post", scored[-1])]
    if len(scored) > 1:
        picks.append(("weakest_post", "Weakest post", scored[0]))
    return [
        {
            "key": key,
            "kind": "post",
            "label": label,
            "publication_id": str(post.id),
            "channel": post.channel,
            "url": post.url,
            "impressions": value,
        }
        for key, label, (_, post, value) in picks
    ]


async def _now_facts(
    session: AsyncSession, brand_id: UUID, week: Week, realm: str, now: datetime
) -> list[dict[str, Any]]:
    waiting = (
        await session.scalars(
            select(Approval.expires_at).where(
                Approval.brand_id == brand_id, Approval.status == "pending"
            )
        )
    ).all()
    soonest = min(waiting) if waiting else None
    open_checkouts = await session.scalar(
        select(func.count()).where(
            Checkout.brand_id == brand_id,
            Checkout.status == "open",
            Checkout.data_realm == realm,
        )
    )
    ideas = await session.scalar(
        select(func.count()).where(
            ContentOpportunity.brand_id == brand_id,
            ContentOpportunity.status == "new",
            ContentOpportunity.data_realm == realm,
        )
    )
    rule = await session.scalar(select(RecoveryRule).where(RecoveryRule.brand_id == brand_id))
    found: list[dict[str, Any]] = [
        {
            "key": "approvals_waiting",
            "kind": "count",
            "label": "Approvals waiting",
            "now": _mv("approvals_waiting", len(waiting), "count", week, realm),
            "soonest_expiry": None if soonest is None else soonest.isoformat(),
            "expires_within_a_day": soonest is not None and soonest - now < timedelta(days=1),
        },
        {
            "key": "open_checkouts",
            "kind": "count",
            "label": "Bookings started and not finished",
            "now": _mv("open_checkouts", int(open_checkouts or 0), "count", week, realm),
            "recovery": None if rule is None else rule.status,
            "recovery_paused_reason": None if rule is None else rule.paused_reason,
        },
        {
            "key": "new_ideas",
            "kind": "count",
            "label": "New ideas to look at",
            "now": _mv("new_ideas", int(ideas or 0), "count", week, realm),
        },
    ]
    return found


# --- actions -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Action:
    key: str
    title: str
    why: str
    page: str
    facts: list[str]
    urgency: int
    stake: Decimal

    def as_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "why": self.why,
            "page": self.page,
            "facts": self.facts,
        }


def _count(fact: dict[str, Any]) -> int:
    v = fact["now"]
    return int(v["value"]) if v["status"] == "ok" else 0


def candidates(facts: list[dict[str, Any]], best_idea: tuple[str, str] | None) -> list[Action]:
    by = {f["key"]: f for f in facts}
    out: list[Action] = []
    approvals = by.get("approvals_waiting")
    if approvals is not None and _count(approvals) > 0:
        n = _count(approvals)
        out.append(
            Action(
                "decide_approvals",
                f"Decide the {n} waiting approval{'s' if n != 1 else ''}",
                "Work waits for a person, and an approval expires if nobody decides.",
                "approvals",
                ["approvals_waiting"],
                2 if approvals["expires_within_a_day"] else 1,
                Decimal(n),
            )
        )
    for fact in facts:
        if fact["kind"] not in ("kpi", "orders"):
            continue
        change = fact["change"]
        if change["status"] != "ok":
            continue
        pct = Decimal(change["value"])
        worse = -pct if fact["higher_is_better"] else pct
        if worse < -DROP_PCT:
            continue
        moved = "fell" if pct < 0 else "rose"
        out.append(
            Action(
                f"look_into:{fact['key']}",
                f"Look into {fact['label'].lower()}",
                f"It {moved} {abs(pct)}% against the week before, the wrong way.",
                "sales" if fact["kind"] == "orders" else "analytics",
                [fact["key"]],
                1,
                abs(pct),
            )
        )
    checkouts = by.get("open_checkouts")
    if checkouts is not None and _count(checkouts) > 0:
        n = _count(checkouts)
        if checkouts["recovery"] == "paused" and checkouts["recovery_paused_reason"]:
            out.append(
                Action(
                    "resume_recovery",
                    "Turn booking follow-ups back on",
                    f"They stopped: {checkouts['recovery_paused_reason']} {n} bookings wait.",
                    RECOVERY_PAGE,
                    ["open_checkouts"],
                    2,
                    Decimal(n),
                )
            )
        elif checkouts["recovery"] is None:
            out.append(
                Action(
                    "start_recovery",
                    "Follow up on unfinished bookings",
                    f"{n} people started a booking and did not finish; nothing follows up yet.",
                    RECOVERY_PAGE,
                    ["open_checkouts"],
                    0,
                    Decimal(n),
                )
            )
    ideas = by.get("new_ideas")
    if ideas is not None and _count(ideas) > 0 and best_idea is not None:
        idea_id, topic = best_idea
        out.append(
            Action(
                "plan_idea",
                f"Plan the best new idea: {topic}"[:200],
                f"It scores highest of the {_count(ideas)} new ideas.",
                f"opportunities/{idea_id}",
                ["new_ideas"],
                0,
                Decimal(_count(ideas)),
            )
        )
    return [a for a in out if all(k in by for k in a.facts)]


def top_three(found: list[Action]) -> list[Action]:
    return sorted(found, key=lambda a: (-a.urgency, -a.stake, a.key))[:3]


async def _best_idea(session: AsyncSession, brand_id: UUID, realm: str) -> tuple[str, str] | None:
    row = (
        await session.execute(
            select(ContentOpportunity.id, ContentOpportunity.topic)
            .where(
                ContentOpportunity.brand_id == brand_id,
                ContentOpportunity.status == "new",
                ContentOpportunity.data_realm == realm,
                ContentOpportunity.score.is_not(None),
            )
            .order_by(ContentOpportunity.score.desc(), ContentOpportunity.id)
            .limit(1)
        )
    ).first()
    return None if row is None else (str(row[0]), str(row[1]))


# --- the review ---------------------------------------------------------------------------------


def _numbers(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The week's own numbers of a review, to tell whether late data changed them: without
    the "right now" counts (always moving) and the calculation ids (new on every run)."""

    def bare(v: Any) -> Any:
        if isinstance(v, dict):
            return {k: bare(x) for k, x in v.items() if k != "calculation_id"}
        if isinstance(v, list):
            return [bare(x) for x in v]
        return v

    return [bare(f) for f in facts if f.get("kind") != "count"]


async def make(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    realm: str = "live",
    now: datetime | None = None,
    today: date | None = None,
    create: bool = True,
) -> tuple[MarketingReview | None, Outcome]:
    """Last week's review, one per brand, week and realm. When it is already there its
    numbers are worked out again: if late data changed them (a platform settled its
    estimate, orders imported later) it is made again in place and audited, else kept.
    ``today`` is the day it is made for (a scheduled run's own due day); by default the
    brand's local date now. With ``create`` False a missing review is not made (None)."""
    await features.require(session, ctx.org_id, "insights")
    moment = now or datetime.now(UTC)
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    zone = brand_zone(brand)
    today = today or moment.astimezone(zone).date()
    week = last_week(today)
    existing = await session.scalar(
        select(MarketingReview)
        .where(
            MarketingReview.brand_id == brand_id,
            MarketingReview.week_start == week.start,
            MarketingReview.data_realm == realm,
        )
        .with_for_update()
    )
    if existing is None and not create:
        return None, "kept"
    org = await session.get(Organization, ctx.org_id)
    currency = org.default_currency if org is not None else "INR"
    facts = [
        *await _kpi_facts(session, ctx, brand_id, week, realm),
        *await _money_facts(session, brand_id, week, zone, realm, currency),
        *await _post_facts(session, brand_id, week, zone, realm, today),
        *await _now_facts(session, brand_id, week, realm, moment),
    ]
    actions = top_three(candidates(facts, await _best_idea(session, brand_id, realm)))
    if existing is not None:
        if _numbers(existing.facts) == _numbers(facts):
            return existing, "kept"
        before = {f["key"]: f for f in _numbers(existing.facts)}
        changed = sorted(f["key"] for f in _numbers(facts) if before.get(f["key"]) != f)
        existing.facts = facts
        existing.actions = [a.as_json() for a in actions]
        existing.method = METHOD
        await session.flush()
        await audit.record(
            session,
            ctx,
            REMADE,
            "marketing_review",
            existing.id,
            {
                "brand_id": str(brand_id),
                "week": [week.start.isoformat(), week.end.isoformat()],
                "changed": changed,
                "actions": [a.key for a in actions],
                "realm": realm,
            },
        )
        await session.refresh(existing)
        return existing, "remade"
    row = MarketingReview(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        week_start=week.start,
        week_end=week.end,
        timezone=brand.timezone,
        method=METHOD,
        facts=facts,
        actions=[a.as_json() for a in actions],
        data_realm=realm,
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        MADE,
        "marketing_review",
        row.id,
        {
            "brand_id": str(brand_id),
            "week": [week.start.isoformat(), week.end.isoformat()],
            "facts": len(facts),
            "actions": [a.key for a in actions],
            "realm": realm,
        },
    )
    await session.refresh(row)
    return row, "made"


async def get(session: AsyncSession, brand_id: UUID, review_id: UUID) -> MarketingReview:
    row = await session.get(MarketingReview, review_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("weekly review")
    return row


async def listed(
    session: AsyncSession, brand_id: UUID, limit: int, offset: int
) -> list[MarketingReview]:
    rows = await session.scalars(
        select(MarketingReview)
        .where(MarketingReview.brand_id == brand_id)
        .order_by(MarketingReview.week_start.desc(), MarketingReview.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows)
