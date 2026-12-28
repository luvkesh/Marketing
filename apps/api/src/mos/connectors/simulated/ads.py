"""Simulated Meta Ads and Google Ads (backlog 7.2.1).

The twins stand in for the brand's ad accounts until the owner connects real ones, under
the platform keys ``simulated_meta_ads`` (channel ``meta_ads``) and
``simulated_google_ads`` (channel ``google_ads``). They serve only the demo realm, make no
network calls and keep everything in the twin's state, shared by every process
(``shared.py``). They answer in the platforms'
own shapes, which the real readers (``mos.connectors.meta_ads.parse``,
``mos.connectors.google_ads.parse``) read, so the same code reads both.

Spend runs on a clock (``clock``, the real one unless a test sets another) within each
platform's documented limits: a Meta day spends at most 25% more than a daily budget and
never past the campaign's spend cap; a Google day at most twice an average daily budget
and a calendar month at most 30.4 times it; a lifetime budget never past its total. Days
are the ad account's, in the brand's own time zone (Asia/Kolkata when none is given).
Each campaign spends from 55% of its budget,
deterministically from its id and the day (most days up to 130% of a daily budget, about
one in seven up to the day's most), on the days it was turned on. Today reads as
the share of the day gone by; the last ``settlement_days`` days read low (85%, 90%, 95%)
and are restated upwards on later reads, as platforms finish counting.

Every account starts with one campaign the brand ran itself before connecting (no tag,
paused): 30 days at a daily budget of 2,000 currency units, ending the day before the
account was first used.

Failure injection: the account reference's last ``:`` part ``auth_expired`` or
``rate_limited`` refuses every call with the platform's own error body (Meta codes 190 and
80004; Google UNAUTHENTICATED and RESOURCE_EXHAUSTED); ``lost`` makes the campaign and then
loses the answer (a transient error), so the worker must find it before making another.
``discrepancy`` (tests) adds to what the platform reports for a campaign's day.
"""

import dataclasses
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final
from zoneinfo import ZoneInfo

from mos.connectors import ads
from mos.connectors.google_ads import parse as google
from mos.connectors.meta_ads import parse as meta
from mos.connectors.ratelimit import BucketSpec
from mos.connectors.sdk import (
    Account,
    AdAccountRead,
    AdBudget,
    AdCampaignRead,
    AdGroupRead,
    AdRead,
    Ads,
    AdSpendRead,
    ApprovedAction,
    CapabilityProfile,
    ConnectorError,
    ExecutionResult,
    Health,
    ObservationDraft,
    PermanentError,
    SpendDay,
    SyncResult,
    SyncWindow,
    TransientError,
    Verification,
)
from mos.connectors.simulated.shared import shared_state
from mos.core.money import exponent

TIME_ZONE: Final = "Asia/Kolkata"
SETTLING: Final = (85, 90, 95)  # percent reported 0, 1 and 2 days after a day
SAMPLE_DAYS: Final = 30
META_OBJECTIVES: Final = frozenset(
    {
        "OUTCOME_TRAFFIC",
        "OUTCOME_SALES",
        "OUTCOME_LEADS",
        "OUTCOME_AWARENESS",
        "OUTCOME_ENGAGEMENT",
        "OUTCOME_APP_PROMOTION",
    }
)
# Advertising channel types, and those a campaign total budget is offered for.
GOOGLE_TYPES: Final = frozenset(
    {"SEARCH", "DISPLAY", "VIDEO", "PERFORMANCE_MAX", "DEMAND_GEN", "SHOPPING"}
)
GOOGLE_TOTAL_BUDGET: Final = frozenset(
    {"SEARCH", "VIDEO", "PERFORMANCE_MAX", "DEMAND_GEN", "SHOPPING"}
)
# The Page the twin's Meta ads run as (the live connector reads the connected account's).
PAGE_ID: Final = "100000000000001"
GOOGLE_FAILURE: Final = "type.googleapis.com/google.ads.googleads.v26.errors.GoogleAdsFailure"


def _basis(*parts: str) -> int:
    """A stable whole number in [0, 10,000) for the given parts (no float near money)."""
    digest = hashlib.sha256("|".join(parts).encode()).digest()
    return int.from_bytes(digest[:8], "big") % 10_000


def _flag(account_ref: str) -> str:
    return account_ref.rsplit(":", 1)[1] if ":" in account_ref else ""


def _dump(body: Any) -> bytes:
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


@dataclass
class _Ad:
    ref: str
    name: str  # tag included
    creative_ref: str
    image_refs: tuple[str, ...]
    text: str
    link: str
    status: str = "paused"  # active | paused | removed
    # Where it sends people, and its form (Meta: lead form) and chat greeting.
    destination: ads.Destination = field(default_factory=ads.Destination)
    form_ref: str | None = None


@dataclass
class _Group:
    ref: str
    name: str  # tag included
    audience: ads.Audience
    status: str = "paused"
    ads: list[_Ad] = field(default_factory=list)


@dataclass
class _Campaign:
    ref: str
    name: str  # as the platform keeps it, tag included
    objective: str
    first_day: date
    last_day: date
    budgets: list[tuple[date, AdBudget]]  # each from its first day
    cap_minor: int | None = None  # Meta's spend cap
    budget_ref: str | None = None  # Google's campaign budget
    status: str = "paused"  # active | paused | removed
    # Days it was on: [first day, last day or None while on].
    on: list[list[date | None]] = field(default_factory=list)
    groups: list[_Group] = field(default_factory=list)
    time_zone: str = TIME_ZONE  # the ad account's

    def budget_on(self, day: date) -> AdBudget:
        found = self.budgets[0][1]
        for start, b in self.budgets:
            if start <= day:
                found = b
        return found

    def was_on(self, day: date) -> bool:
        return any(s is not None and s <= day and (e is None or day <= e) for s, e in self.on)


@dataclass
class _AdAccount:
    ref: str
    platform_id: str
    currency: str
    campaigns: list[_Campaign] = field(default_factory=list)
    # The zone its days are counted in: the business's own (``Account.time_zone``).
    time_zone: str = TIME_ZONE
    made: int = 0
    extra: dict[tuple[str, date], int] = field(default_factory=dict)
    # Uploaded images by sha256 (Meta: hash; Google: asset resource name), and objects
    # made below campaigns, for ids.
    images: dict[str, str] = field(default_factory=dict)
    objects: int = 0
    # Meta's locale ids the twin answered Targeting Search with (its own ids).
    locales: dict[str, int] = field(default_factory=dict)
    # Lead forms made with form ads, by the platform's id.
    forms: dict[str, ads.LeadForm] = field(default_factory=dict)


class _SimulatedAds:
    """What both twins share: the clock, spend within the platform's limits, the actions."""

    platform: str
    channel: str
    rules: Ads

    def __init__(self) -> None:
        self._accounts: dict[str, _AdAccount] = {}
        self.clock: Callable[[], datetime] = lambda: datetime.now(UTC)
        self.profile = CapabilityProfile(
            platform=self.platform,
            version="1",
            channel=self.channel,
            simulated=True,
            sync_resources=(ads.SPEND,),
            metrics=("spend", "impressions", "clicks"),
            actions=ads.ACTIONS,
            rate_limit=BucketSpec(capacity=30, refill_per_second=0.5),
            # Not stated on the pages read (7.2.2 and 7.2.3 settle it for the live
            # connectors): the twins restate the last three days.
            settlement_days=len(SETTLING),
            ads=self.rules,
        )

    # Platform shapes, per twin.

    def _new_id(self, account: _AdAccount, kind: str) -> str:
        raise NotImplementedError

    def _error(self, flag: str) -> ConnectorError:
        raise NotImplementedError

    def _account_body(self, a: _AdAccount) -> bytes:
        raise NotImplementedError

    def _campaigns_body(self, a: _AdAccount) -> bytes:
        raise NotImplementedError

    def _read_campaigns(self, raw: bytes, currency: str) -> tuple[AdCampaignRead, ...]:
        raise NotImplementedError

    def _read_account(self, raw: bytes) -> AdAccountRead:
        raise NotImplementedError

    def _spend_body(self, a: _AdAccount, rows: list[tuple[_Campaign, date, int]]) -> bytes:
        raise NotImplementedError

    def _read_spend(self, raw: bytes, currency: str) -> tuple[SpendDay, ...]:
        raise NotImplementedError

    def _check_new(self, a: _AdAccount, new: ads.Create) -> None:
        raise NotImplementedError

    def _created_body(self, c: _Campaign) -> bytes:
        raise NotImplementedError

    def _changed_body(self, c: _Campaign) -> bytes:
        raise NotImplementedError

    def _object_id(self, a: _AdAccount, kind: str) -> str:
        raise NotImplementedError

    def _upload_body(self, a: _AdAccount, image: ads.Image, ref: str) -> bytes:
        raise NotImplementedError

    def _read_upload(self, raw: bytes) -> str:
        raise NotImplementedError

    def _groups_read(self, a: _AdAccount, c: _Campaign) -> tuple[AdGroupRead, ...]:
        raise NotImplementedError

    # The simulated account.

    def today(self, zone: str = TIME_ZONE) -> date:
        return self.clock().astimezone(ZoneInfo(zone)).date()

    def _account(self, account_ref: str, currency: str, time_zone: str = TIME_ZONE) -> _AdAccount:
        found = self._accounts.get(account_ref)
        if found is None:
            found = _AdAccount(account_ref, "", currency, time_zone=time_zone)
            found.platform_id = self._new_id(found, "account")
            last = self.today(time_zone) - timedelta(days=1)
            first = last - timedelta(days=SAMPLE_DAYS - 1)
            sample = _Campaign(
                ref=self._new_id(found, "campaign"),
                name="Always on (before connecting)",
                objective=self._sample_objective,
                first_day=first,
                last_day=last,
                budgets=[(first, AdBudget("daily", 2_000 * 10 ** exponent(currency)))],
                on=[[first, last]],
                time_zone=time_zone,
            )
            if not self.rules.spend_cap:
                sample.budget_ref = self._new_id(found, "budget")
            found.campaigns.append(sample)
            self._accounts[account_ref] = found
        return found

    _sample_objective = ""

    def _open(self, account: Account) -> _AdAccount:
        if account.realm != "demo":
            raise PermanentError("simulated connectors serve only the demo realm")
        flag = _flag(account.account_ref)
        if flag in ("auth_expired", "rate_limited"):
            raise self._error(flag)
        return self._account(account.account_ref, account.currency, account.time_zone or TIME_ZONE)

    def reset(self) -> None:
        self._accounts = {}

    def discrepancy(self, account_ref: str, campaign_ref: str, day: date, extra_minor: int) -> None:
        """The platform reports ``extra_minor`` more for the day than it spent (tests)."""
        a = self._accounts[account_ref]
        a.extra[(campaign_ref, day)] = a.extra.get((campaign_ref, day), 0) + extra_minor

    def made(self, account_ref: str) -> int:
        """Campaigns the product made in the account (tests)."""
        return self._accounts[account_ref].made if account_ref in self._accounts else 0

    # Spend within the platform's rules.

    def _final(self, c: _Campaign, until: date) -> dict[date, int]:
        """What the campaign spends on each day up to ``until``, once counted."""
        out: dict[date, int] = {}
        spent, month, month_key = 0, 0, (0, 0)
        day = c.first_day
        n_num, n_den = self.rules.day_most
        while day <= min(c.last_day, until):
            if (day.year, day.month) != month_key:
                month, month_key = 0, (day.year, day.month)
            b = c.budget_on(day)
            amount = 0
            if c.was_on(day):
                k = _basis(c.ref, day.isoformat())
                if b.kind == "daily":
                    # Most days 55% to 130% of the budget; about one in seven up to the
                    # most a day may spend.
                    most = b.amount_minor * n_num // n_den
                    low = b.amount_minor * 55 // 100
                    spike = _basis(c.ref, day.isoformat(), "spike") < 1_500
                    high = most if spike else min(most, b.amount_minor * 130 // 100)
                    amount = low + (high - low) * k // 10_000
                    if self.rules.month_most is not None:
                        m_num, m_den = self.rules.month_most
                        amount = min(amount, max(0, b.amount_minor * m_num // m_den - month))
                else:
                    days = (c.last_day - c.first_day).days + 1
                    amount = b.amount_minor * (8_000 + 4 * k // 10) // (10_000 * days)
                    amount = min(amount, max(0, b.amount_minor - spent))
                if c.cap_minor is not None:
                    amount = min(amount, max(0, c.cap_minor - spent))
            out[day] = amount
            spent += amount
            month += amount
            day += timedelta(days=1)
        return out

    def _reported(
        self, a: _AdAccount, c: _Campaign, first: date, last: date
    ) -> list[tuple[date, int]]:
        today = self.today(a.time_zone)
        local = self.clock().astimezone(ZoneInfo(a.time_zone))
        gone = local.hour * 3600 + local.minute * 60 + local.second
        out = []
        for day, amount in self._final(c, min(last, today)).items():
            if day < first:
                continue
            age = (today - day).days
            if age < len(SETTLING):
                amount = amount * SETTLING[age] // 100
            if age == 0:
                amount = amount * gone // 86_400
            amount += a.extra.get((c.ref, day), 0)
            if amount > 0 or c.was_on(day):
                out.append((day, amount))
        return out

    def spent(self, account_ref: str, campaign_ref: str, before: date | None = None) -> int:
        """Everything the campaign has spent so far (today too), fully counted, or only on
        the days before ``before`` (tests)."""
        a = self._accounts[account_ref]
        c = next(x for x in a.campaigns if x.ref == campaign_ref)
        days = self._final(c, self.today(a.time_zone))
        return sum(v for d, v in days.items() if before is None or d < before)

    # The connector contract.

    async def verify_connection(self, account: Account) -> Health:
        if account.realm != "demo":
            return Health(False, "simulated connectors serve only the demo realm")
        if _flag(account.account_ref) == "auth_expired":
            return Health(False, "simulated sign-in expired")
        return Health(True, f"simulated {self.rules.name} account reachable")

    async def ad_account(self, account: Account) -> AdAccountRead:
        return self._read_account(self._account_body(self._open(account)))

    async def campaigns(self, account: Account) -> tuple[AdCampaignRead, ...]:
        a = self._open(account)
        return self._read_campaigns(self._campaigns_body(a), a.currency)

    def _spend_raw(self, a: _AdAccount, window: SyncWindow) -> bytes:
        rows = [
            (c, day, amount)
            for c in a.campaigns
            for day, amount in self._reported(a, c, window.start, window.end)
        ]
        return self._spend_body(a, rows)

    async def spend(self, account: Account, window: SyncWindow) -> tuple[SpendDay, ...]:
        a = self._open(account)
        return self._read_spend(self._spend_raw(a, window), a.currency)

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        a = self._open(account)
        if resource != ads.SPEND:
            raise PermanentError(f"unknown resource {resource!r}")
        raw = self._spend_raw(a, window)
        days = self._read_spend(raw, a.currency)
        drafts: list[ObservationDraft] = []
        for d in days:
            common: dict[str, Any] = {
                "period_start": d.day,
                "period_end": d.day,
                "grain": "day",
                "channel": self.channel,
                "entity_type": "ad_campaign",
                "entity_id": d.campaign_ref,
            }
            drafts.append(
                ObservationDraft("spend", value=d.spend_minor, currency=a.currency, **common)
            )
            for key, value in (("impressions", d.impressions), ("clicks", d.clicks)):
                if value is not None:
                    drafts.append(ObservationDraft(key, value=value, **common))
        read = AdSpendRead(a.currency, a.time_zone, self.today(a.time_zone), days)
        return SyncResult(raw, "application/json", tuple(drafts), ad_spend=read)

    def _find(self, a: _AdAccount, ref: str) -> _Campaign:
        found = next((c for c in a.campaigns if c.ref == ref and c.status != "removed"), None)
        if found is None:
            raise PermanentError("no such campaign in the ad account")
        return found

    def _create(self, account: Account, a: _AdAccount, action: ApprovedAction) -> ExecutionResult:
        new = ads.read_create(action.payload)
        if new.time_zone != a.time_zone:
            raise PermanentError(f"the ad account's days are in {a.time_zone}")
        if new.first_day < self.today(a.time_zone):
            raise PermanentError("a campaign cannot start in the past")
        if new.budget.kind not in self.rules.budget_kinds:
            raise PermanentError(f"{self.rules.name} takes no {new.budget.kind} budget")
        reserved = ads.check_reserved(
            self.rules,
            new.budget,
            new.first_day,
            new.last_day,
            new.time_zone,
            new.spend,
            a.currency,
        )
        self._check_new(a, new)
        group_in, ad_in = ads.read_groups(action.payload)
        self._check_groups(new.objective, group_in, ad_in)
        tag = ads.tag(new.campaign_key)
        if any(c.status != "removed" and ads.tag_of(c.name) == tag for c in a.campaigns):
            raise PermanentError("the campaign was made already; find it instead")
        # Made paused, with the platform's own cap no higher than what was reserved.
        c = _Campaign(
            ref=self._new_id(a, "campaign"),
            name=ads.tagged(new.name, new.campaign_key),
            objective=new.objective,
            first_day=new.first_day,
            last_day=new.last_day,
            budgets=[(new.first_day, new.budget)],
            time_zone=a.time_zone,
        )
        if self.rules.spend_cap:
            c.cap_minor = reserved
        else:
            c.budget_ref = self._new_id(a, "budget")
        a.campaigns.append(c)
        a.made += 1
        # Its ad group and ad, paused too; the ad's images are uploaded first.
        if group_in is not None:
            g = self._make_group(a, c, group_in)
            if ad_in is not None:
                self._make_ad(a, c, g, ad_in)
        # Read back before it can spend: only a campaign that reads as asked is turned on.
        read = next(
            r for r in self._read_campaigns(self._campaigns_body(a), a.currency) if r.ref == c.ref
        )
        if read.budget != new.budget or (self.rules.spend_cap and read.spend_cap_minor is None):
            return ExecutionResult("failed", c.ref, self._created_body(c), "read back differs")
        if not self._groups_as_asked(self._groups_read(a, c), group_in, ad_in):
            return ExecutionResult("failed", c.ref, self._created_body(c), "read back differs")
        if new.activate:
            for g in c.groups:
                g.status = "active"
                for ad in g.ads:
                    ad.status = "active"
            self._turn(c, on=True)
        if _flag(account.account_ref) == "lost":
            raise TransientError("simulated timeout after the campaign was made")
        return ExecutionResult("succeeded", c.ref, self._created_body(c))

    # Ad groups and ads (backlog 7.4.2 part 2).

    def _check_groups(
        self, objective: str, group: ads.AdGroupIn | None, ad: ads.AdIn | None
    ) -> None:
        if group is None:
            return
        ads.check_destination(self.rules, objective, group, ad)
        refused = ads.audience_refusals(self.rules, group.audience)
        if refused:
            raise PermanentError("; ".join(refused))

    def _upload(self, a: _AdAccount, image: ads.Image) -> str:
        """An image uploaded once per account (the platform keeps it by its content)."""
        if image.mime not in ("image/jpeg", "image/png"):
            raise PermanentError(f"{self.rules.name} takes JPEG or PNG images here")
        if image.sha256 not in a.images:
            a.objects += 1
            ref = self._object_id(a, "image")
            a.images[image.sha256] = self._read_upload(self._upload_body(a, image, ref))
        return a.images[image.sha256]

    def _make_group(self, a: _AdAccount, c: _Campaign, new: ads.AdGroupIn) -> _Group:
        if any(ads.tag_of(g.name) == ads.tag(new.key) for g in c.groups):
            raise PermanentError("the ad group was made already; find it instead")
        a.objects += 1
        g = _Group(self._object_id(a, "group"), ads.tagged(new.name, new.key), new.audience)
        c.groups.append(g)
        return g

    def _make_ad(self, a: _AdAccount, c: _Campaign, g: _Group, new: ads.AdIn) -> _Ad:
        if any(ads.tag_of(x.name) == ads.tag(new.key) for x in g.ads):
            raise PermanentError("the ad was made already; find it instead")
        images = tuple(self._upload(a, i) for i in new.creative.images)
        destination = new.creative.destination
        if g.ads and g.ads[0].destination.kind != destination.kind:
            raise PermanentError("an ad set's ads all send people to the same place")
        form_ref = None
        if destination.form is not None:
            # The form first (``POST /{page_id}/leadgen_forms``), then the ad that opens it.
            a.objects += 1
            form_ref = self._object_id(a, "form")
            a.forms[form_ref] = destination.form
        a.objects += 1
        creative = self._object_id(a, "creative")
        a.objects += 1
        ad = _Ad(
            self._object_id(a, "ad"),
            ads.tagged(new.name, new.key),
            creative,
            images,
            new.creative.text,
            new.creative.link,
            destination=destination,
            form_ref=form_ref,
        )
        g.ads.append(ad)
        return ad

    def _groups_as_asked(
        self,
        groups: tuple[AdGroupRead, ...],
        group: ads.AdGroupIn | None,
        ad: ads.AdIn | None,
        status: str | None = None,
    ) -> bool:
        if group is None:
            return True
        found = next((g for g in groups if g.tag == ads.tag(group.key)), None)
        if found is None or ads.read_audience(found.audience) != group.audience:
            return False
        if status is not None and found.status != status:
            return False
        if ad is None:
            return True
        made = next((x for x in found.ads if x.tag == ads.tag(ad.key)), None)
        if made is None or len(made.image_refs) != len(ad.creative.images):
            return False
        if not reads_as_sent(made, ad):
            return False
        return status is None or made.status == status

    async def ad_groups(self, account: Account, campaign_ref: str) -> tuple[AdGroupRead, ...]:
        a = self._open(account)
        return self._groups_read(a, self._find(a, campaign_ref))

    def _turn(self, c: _Campaign, *, on: bool) -> None:
        today = self.today(c.time_zone)
        if on and c.status != "active":
            c.status = "active"
            c.on.append([max(today, c.first_day), None])
        elif not on and c.status == "active":
            c.status = "paused"
            c.on[-1][1] = today

    def _change(self, a: _AdAccount, action: ApprovedAction) -> ExecutionResult:
        change = ads.read_budget_change(action.payload)
        c = self._find(a, change.campaign_ref)
        current = c.budget_on(self.today(a.time_zone))
        if change.budget.kind != current.kind:
            raise PermanentError("a campaign's budget type cannot change")
        if change.time_zone != a.time_zone or change.last_day != c.last_day:
            raise PermanentError("the change covers other days than the campaign")
        if change.first_day < self.today(a.time_zone):
            raise PermanentError("a budget changes from today on")
        spent = sum(self._final(c, self.today(a.time_zone)).values())
        if change.budget.kind == "lifetime":
            most = max(0, change.budget.amount_minor - spent)
            if change.spend.currency != a.currency or most > change.spend.total_minor:
                raise PermanentError("the new total could spend more than was reserved")
        else:
            ads.check_reserved(
                self.rules,
                change.budget,
                change.first_day,
                change.last_day,
                change.time_zone,
                change.spend,
                a.currency,
            )
        c.budgets = [(s, b) for s, b in c.budgets if s < change.first_day]
        c.budgets.append((change.first_day, change.budget))
        if self.rules.spend_cap:
            # What it spent before the days the new reservation covers, and that reservation:
            # a new total covers the whole campaign.
            before = sum(
                v
                for d, v in self._final(c, self.today(a.time_zone)).items()
                if d < change.spend.first_day
            )
            c.cap_minor = before + change.spend.total_minor
        return ExecutionResult("succeeded", c.ref, self._changed_body(c))

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        a = self._open(account)
        if action.action_type == ads.CREATE:
            return self._create(account, a, action)
        if action.action_type == ads.BUDGET:
            return self._change(a, action)
        if action.action_type in (ads.PAUSE, ads.RESUME):
            c = self._find(a, str(action.payload.get("campaign_ref", "")))
            if action.action_type == ads.RESUME and c.last_day < self.today(a.time_zone):
                raise PermanentError("the campaign's last day has passed")
            self._turn(c, on=action.action_type == ads.RESUME)
            return ExecutionResult("succeeded", c.ref, self._changed_body(c))
        if action.action_type == ads.CREATIVE:
            return self._swap(a, action)
        if action.action_type == ads.AUDIENCE:
            return self._retarget(a, action)
        raise PermanentError(f"{action.action_type} is not built for the twin yet")

    def _group(self, a: _AdAccount, campaign_ref: str, group_ref: str) -> tuple[_Campaign, _Group]:
        c = self._find(a, campaign_ref)
        g = next((x for x in c.groups if x.ref == group_ref and x.status != "removed"), None)
        if g is None:
            raise PermanentError("no such ad group in the campaign")
        return c, g

    def _swap(self, a: _AdAccount, action: ApprovedAction) -> ExecutionResult:
        """A new ad with the new creative, made paused, read back and turned on; then the ad
        it replaces paused (Meta's creatives take no new content once made)."""
        swap = ads.read_creative_swap(action.payload)
        c, g = self._group(a, swap.campaign_ref, swap.ad_group_ref)
        if c.objective not in self.rules.objectives_for(swap.ad.creative.destination.kind):
            raise PermanentError(f"{self.rules.name} makes no such ads for {c.objective} here")
        old = next((x for x in g.ads if x.ref == swap.replaces_ref), None)
        if old is None:
            raise PermanentError("the ad it replaces is not in the ad group")
        new = self._make_ad(a, c, g, swap.ad)
        read = next(r for r in self._groups_read(a, c) if r.ref == g.ref)
        made = next((x for x in read.ads if x.ref == new.ref), None)
        if made is None or len(made.image_refs) != len(swap.ad.creative.images):
            return ExecutionResult("failed", new.ref, _dump({"id": new.ref}), "read back differs")
        if not reads_as_sent(made, swap.ad):
            return ExecutionResult("failed", new.ref, _dump({"id": new.ref}), "read back differs")
        new.status = "active"
        if old.status != "removed":
            old.status = "paused"
        return ExecutionResult("succeeded", new.ref, _dump({"id": new.ref}))

    def _retarget(self, a: _AdAccount, action: ApprovedAction) -> ExecutionResult:
        change = ads.read_audience_change(action.payload)
        c, g = self._group(a, change.campaign_ref, change.ad_group_ref)
        refused = ads.audience_refusals(self.rules, change.audience)
        if refused:
            raise PermanentError("; ".join(refused))
        g.audience = change.audience
        return ExecutionResult("succeeded", g.ref, self._changed_body(c))

    async def find_made(self, account: Account, action: ApprovedAction) -> ExecutionResult | None:
        a = self._open(account)
        listed = self._read_campaigns(self._campaigns_body(a), a.currency)
        if action.action_type in (ads.CREATIVE, ads.AUDIENCE):
            ref = self._changed_ref(a, action)
            return None if ref is None else ExecutionResult("succeeded", ref, _dump({"id": ref}))
        if action.action_type == ads.CREATE:
            tag = ads.tag(str(action.payload.get("campaign_key", "")))
            found = next((r for r in listed if r.tag == tag and r.status != "removed"), None)
        else:
            ref = str(action.payload.get("campaign_ref", ""))
            found = next((r for r in listed if r.ref == ref), None)
            if found is not None and not self._reads_as_asked(found, action):
                found = None
        if found is None:
            return None
        return ExecutionResult("succeeded", found.ref, _dump({"id": found.ref}))

    def _reads_as_asked(self, read: AdCampaignRead, action: ApprovedAction) -> bool:
        if action.action_type == ads.PAUSE:
            return read.status == "paused"
        if action.action_type == ads.RESUME:
            return read.status == "active"
        if action.action_type == ads.BUDGET:
            return read.budget == ads.read_budget_change(action.payload).budget
        new = ads.read_create(action.payload)
        status = "active" if new.activate else "paused"
        if read.budget != new.budget or read.status != status:
            return False
        group, ad = ads.read_groups(action.payload)
        a = self._accounts[self._account_of(read.ref)]
        c = self._find(a, read.ref)
        return self._groups_as_asked(self._groups_read(a, c), group, ad, status)

    def _changed_ref(self, a: _AdAccount, action: ApprovedAction) -> str | None:
        """A creative swap's new ad, or the changed ad group, once it reads as asked."""
        campaign_ref = str(action.payload.get("campaign_ref", ""))
        group_ref = str(action.payload.get("ad_group_ref", ""))
        c = next((x for x in a.campaigns if x.ref == campaign_ref), None)
        if c is None:
            return None
        read = next((g for g in self._groups_read(a, c) if g.ref == group_ref), None)
        if read is None:
            return None
        if action.action_type == ads.AUDIENCE:
            asked = ads.read_audience_change(action.payload).audience
            return read.ref if ads.read_audience(read.audience) == asked else None
        swap = ads.read_creative_swap(action.payload)
        new = next((x for x in read.ads if x.tag == ads.tag(swap.ad.key)), None)
        old = next((x for x in read.ads if x.ref == swap.replaces_ref), None)
        if new is None or new.status != "active" or (old is not None and old.status == "active"):
            return None
        return new.ref

    def _account_of(self, campaign_ref: str) -> str:
        return next(
            k for k, a in self._accounts.items() if any(c.ref == campaign_ref for c in a.campaigns)
        )

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        a = self._open(account)
        if action.action_type in (ads.CREATIVE, ads.AUDIENCE):
            ref = self._changed_ref(a, action)
            if ref is None or ref != result.platform_ref:
                return Verification(False, "the ad group does not read as asked")
            return Verification(True, f"{self.rules.name} reads the ad group as asked")
        listed = self._read_campaigns(self._campaigns_body(a), a.currency)
        read = next((r for r in listed if r.ref == result.platform_ref), None)
        if read is None:
            return Verification(False, "the campaign is not in the ad account")
        if not self._reads_as_asked(read, action):
            return Verification(False, "the campaign does not read as asked")
        return Verification(True, f"{self.rules.name} reads the campaign as asked")


def reads_as_sent(made: AdRead, sent: ads.AdIn) -> bool:
    """An ad read back sends people where it was asked to, with its form when it has one."""
    kind = sent.creative.destination.kind
    return made.destination == kind and (made.form_ref is not None) == (kind == ads.FORM)


# Practice people who send a form ad's form (names only; numbers and addresses are made up
# from the lead's id and never reach anyone: the realm is demo).
_LEAD_NAMES: Final = (
    "Asha Rao",
    "Ravi Kumar",
    "Meera Shah",
    "Imran Khan",
    "Priya Nair",
    "Vikram Singh",
    "Neha Gupta",
    "Arjun Mehta",
)
_LEAD_CITIES: Final = ("Mumbai", "Pune", "Delhi", "Bengaluru", "Chennai", "Kolkata")


def _leads_on(c: _Campaign, ad: _Ad, day: date) -> int:
    """0 to 3 leads a day the ad's campaign was on, the same on every read."""
    return _basis(ad.ref, day.isoformat(), "leads") % 4


def _lead_item(a: _AdAccount, ad: _Ad, form: ads.LeadForm, day: date, n: int) -> dict[str, Any]:
    """A lead as ``/{form_id}/leads`` gives it: ``field_data`` and, when the form has a
    consent box, ``custom_disclaimer_responses`` (ticked for about half of them)."""
    ref = str(120_400_000_000_000_000 + _basis(ad.ref, day.isoformat(), str(n)) * 100 + n)
    who = _basis(ref, "who")
    name = _LEAD_NAMES[who % len(_LEAD_NAMES)]
    values = {
        "full_name": name,
        "phone_number": f"+9198{_basis(ref, 'phone'):04d}{who % 10_000:04d}",
        "email": f"{name.split()[0].lower()}.{who % 1000}@example.com",
        "city": _LEAD_CITIES[who % len(_LEAD_CITIES)],
    }
    asked = {"phone": "phone_number"}
    data = [{"name": asked.get(f, f), "values": [values[asked.get(f, f)]]} for f in form.fields]
    data += [{"name": q.key, "values": [f"Answer {n + 1}"]} for q in form.questions]
    moment = datetime.combine(day, datetime.min.time()).replace(
        hour=9 + (n * 3) % 12, tzinfo=ZoneInfo(a.time_zone)
    )
    item: dict[str, Any] = {
        "id": ref,
        "created_time": moment.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "ad_id": ad.ref,
        "form_id": ad.form_ref,
        "field_data": data,
    }
    if form.consent:
        item["custom_disclaimer_responses"] = [
            {"checkbox_key": meta.CONSENT_BOX, "is_checked": _basis(ref, "yes") % 2 == 0}
        ]
    return item


def _impressions(c: _Campaign, day: date, amount: int, currency: str) -> tuple[int, int]:
    """A plausible audience for the spend: CPM 150 to 350 currency units, CTR 0.8 to 2.5%."""
    cpm = 150 + 200 * _basis(c.ref, day.isoformat(), "cpm") // 10_000
    impressions = amount * 1000 // (cpm * 10 ** exponent(currency))
    ctr = 80 + 170 * _basis(c.ref, day.isoformat(), "ctr") // 10_000  # per 10,000
    return impressions, impressions * ctr // 10_000


@shared_state("_accounts", edits=("reset", "discrepancy"))
class SimulatedMetaAds(_SimulatedAds):
    platform = "simulated_meta_ads"
    channel = "meta_ads"
    rules = Ads(
        name="Simulated Meta Ads",
        budget_kinds=("daily", "lifetime"),
        objectives=tuple(sorted(META_OBJECTIVES)),
        day_most=(5, 4),
        spend_cap=True,
        audience_fields=frozenset(
            {"locations", "local_places", "ages", "genders", "languages", "interests"}
        ),
        ad_group_objectives=frozenset(meta.AD_SET_GOALS),
        ad_objectives=frozenset(meta.AD_SET_GOALS),
        chat_objectives=meta.CHAT_OBJECTIVES,
        form_objectives=meta.FORM_OBJECTIVES,
    )
    _sample_objective = "OUTCOME_TRAFFIC"

    def __init__(self) -> None:
        super().__init__()
        # Leads come from the forms in its ads (resource ``ad_leads``).
        self.profile = dataclasses.replace(
            self.profile,
            sync_resources=(ads.SPEND, ads.LEADS),
            metrics=(*self.profile.metrics, "leads"),
        )

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        if resource != ads.LEADS:
            return await super().sync(account, resource, window)
        a = self._open(account)
        today = self.today(a.time_zone)
        items: list[dict[str, Any]] = []
        counts: dict[tuple[str, date], int] = {}
        for c in a.campaigns:
            for g in c.groups:
                for ad in g.ads:
                    if ad.form_ref is None or ad.destination.form is None:
                        continue
                    day = window.start
                    while day <= min(window.end, today):
                        n = _leads_on(c, ad, day) if c.was_on(day) else 0
                        if c.was_on(day):
                            counts[(c.ref, day)] = counts.get((c.ref, day), 0) + n
                        items += [_lead_item(a, ad, ad.destination.form, day, i) for i in range(n)]
                        day += timedelta(days=1)
        raw = _dump({"data": items, "paging": {}})
        by_form: dict[str, list[dict[str, Any]]] = {}
        for item in items:
            by_form.setdefault(item["form_id"], []).append(item)
        read = tuple(
            lead
            for form_ref, listed in by_form.items()
            for lead in meta.leads(_dump({"data": listed}), form_ref)
        )
        # Every day a form ad ran, its leads counted (0 is a day it ran and none came).
        drafts = tuple(
            ObservationDraft(
                "leads",
                value=n,
                period_start=day,
                period_end=day,
                grain="day",
                channel=self.channel,
                entity_type="ad_campaign",
                entity_id=ref,
            )
            for (ref, day), n in sorted(counts.items())
        )
        return SyncResult(raw, "application/json", drafts, ad_leads=read)

    def _new_id(self, account: _AdAccount, kind: str) -> str:
        seed = int(hashlib.sha256(f"{account.ref}|{kind}".encode()).hexdigest()[:8], 16)
        n = len(account.campaigns) + (1 if kind == "campaign" else 0)
        return str(120_200_000_000_000_000 + seed * 1000 + n)

    def _error(self, flag: str) -> ConnectorError:
        code, status = (190, 400) if flag == "auth_expired" else (80004, 400)
        body = _dump({"error": {"message": "(simulated)", "type": "OAuthException", "code": code}})
        return meta.error(body, status)

    def _account_body(self, a: _AdAccount) -> bytes:
        spent = sum(sum(self._final(c, self.today(a.time_zone)).values()) for c in a.campaigns)
        return _dump(
            {
                "id": f"act_{a.platform_id}",
                "name": "Simulated ad account",
                "currency": a.currency,
                "timezone_name": a.time_zone,
                "account_status": 1,
                "amount_spent": str(meta.budget_value(spent, a.currency)),
                "spend_cap": "0",
            }
        )

    def _read_account(self, raw: bytes) -> AdAccountRead:
        return meta.ad_account(raw)

    def _time(self, day: date, zone: str, end: bool = False) -> str:
        moment = datetime.combine(day + timedelta(days=1 if end else 0), datetime.min.time())
        return moment.replace(tzinfo=ZoneInfo(zone)).strftime("%Y-%m-%dT%H:%M:%S%z")

    def _item(self, c: _Campaign, currency: str) -> dict[str, Any]:
        b = c.budget_on(self.today(c.time_zone))
        value = str(meta.budget_value(b.amount_minor, currency))
        return {
            "id": c.ref,
            "name": c.name,
            "objective": c.objective,
            "status": {"active": "ACTIVE", "paused": "PAUSED", "removed": "DELETED"}[c.status],
            "effective_status": "ACTIVE" if c.status == "active" else "PAUSED",
            "daily_budget": value if b.kind == "daily" else "0",
            "lifetime_budget": value if b.kind == "lifetime" else "0",
            "spend_cap": (
                str(meta.budget_value(c.cap_minor, currency))
                if c.cap_minor is not None
                else str(meta.NO_SPEND_CAP)
            ),
            "start_time": self._time(c.first_day, c.time_zone),
            # Meta's stop time is the moment it ends; the day before is its last.
            "stop_time": self._time(c.last_day, c.time_zone, end=True),
        }

    def _campaigns_body(self, a: _AdAccount) -> bytes:
        return _dump({"data": [self._item(c, a.currency) for c in a.campaigns], "paging": {}})

    def _read_campaigns(self, raw: bytes, currency: str) -> tuple[AdCampaignRead, ...]:
        return meta.campaigns(raw, currency)

    def _spend_body(self, a: _AdAccount, rows: list[tuple[_Campaign, date, int]]) -> bytes:
        data = []
        for c, day, amount in rows:
            impressions, clicks = _impressions(c, day, amount, a.currency)
            data.append(
                {
                    "campaign_id": c.ref,
                    "date_start": day.isoformat(),
                    "date_stop": day.isoformat(),
                    "spend": str(_major(amount, a.currency)),
                    "impressions": str(impressions),
                    "clicks": str(clicks),
                    "account_currency": a.currency,
                }
            )
        return _dump({"data": data, "paging": {}})

    def _read_spend(self, raw: bytes, currency: str) -> tuple[SpendDay, ...]:
        return meta.insights(raw, currency)

    def _check_new(self, a: _AdAccount, new: ads.Create) -> None:
        if new.objective not in META_OBJECTIVES:
            raise PermanentError(f"Meta takes no objective {new.objective!r}")
        # "allowed only for ad sets with a duration … longer than 24 hours"
        if new.budget.kind == "daily" and new.last_day == new.first_day:
            raise PermanentError("a daily budget needs a campaign longer than a day")

    def _created_body(self, c: _Campaign) -> bytes:
        return _dump({"id": c.ref})

    def _changed_body(self, c: _Campaign) -> bytes:
        return _dump({"success": True})

    def _object_id(self, a: _AdAccount, kind: str) -> str:
        seed = int(hashlib.sha256(f"{a.ref}|{kind}".encode()).hexdigest()[:8], 16)
        return str(120_300_000_000_000_000 + seed * 1000 + a.objects)

    def _upload_body(self, a: _AdAccount, image: ads.Image, ref: str) -> bytes:
        digest = hashlib.sha256(f"{image.sha256}|{ref}".encode()).hexdigest()[:32]
        name = f"{image.sha256[:12]}.jpg"
        return _dump({"images": {name: {"hash": digest, "url": f"https://simulated/{digest}"}}})

    def _read_upload(self, raw: bytes) -> str:
        return meta.image_hashes(raw)[0]

    def _locales(self, a: _AdAccount, audience: ads.Audience) -> dict[str, int]:
        """Targeting Search (``type=adlocale``) as the twin answers it: its own ids."""
        for code in audience.languages:
            a.locales.setdefault(
                code, 100_000 + sum((ord(ch) - 96) * 27**i for i, ch in enumerate(code))
            )
        return a.locales

    @staticmethod
    def _keys(audience: ads.Audience) -> dict[str, str]:
        """Targeting Search (``type=adgeolocation``) as the twin answers it: its own keys
        for states and cities, found by name, never Meta's."""
        return {
            code: str(200_000 + int(hashlib.sha256(code.casefold().encode()).hexdigest()[:6], 16))
            for code in audience.locations
            if "-" in code
        }

    def _groups_read(self, a: _AdAccount, c: _Campaign) -> tuple[AdGroupRead, ...]:
        sets, listed = [], []
        keys: dict[str, str] = {}
        status = {"active": "ACTIVE", "paused": "PAUSED", "removed": "DELETED"}
        for g in c.groups:
            destination = g.ads[0].destination.kind if g.ads else ads.WEBSITE
            sets.append(
                {
                    "id": g.ref,
                    "name": g.name,
                    "campaign_id": c.ref,
                    "status": status[g.status],
                    "targeting": meta.targeting(
                        g.audience, self._locales(a, g.audience), self._keys(g.audience)
                    ),
                    "billing_event": meta.BILLING_EVENT,
                    "optimization_goal": meta.ad_set_goal(c.objective, destination),
                    "bid_strategy": meta.BID_STRATEGY,
                }
                | meta.ad_set_fields(PAGE_ID, destination)
            )
            for ad in g.ads:
                effective = status[ad.status]
                if ad.status == "active" and (g.status != "active" or c.status != "active"):
                    effective = "ADSET_PAUSED" if g.status != "active" else "CAMPAIGN_PAUSED"
                listed.append(
                    {
                        "id": ad.ref,
                        "name": ad.name,
                        "adset_id": g.ref,
                        "status": status[ad.status],
                        "effective_status": effective,
                        "creative": {
                            "id": ad.creative_ref,
                            "object_story_spec": {
                                "page_id": PAGE_ID,
                                "link_data": meta.link_data(
                                    ads.Creative("", ad.text, ad.link, (), ad.destination),
                                    ad.image_refs[0],
                                    ad.form_ref,
                                ),
                            },
                        },
                    }
                )
            keys |= self._keys(g.audience)
        return meta.ad_sets(
            _dump({"data": sets, "paging": {}}),
            _dump({"data": listed, "paging": {}}),
            a.locales,
            keys,
        )


@shared_state("_accounts", edits=("reset", "discrepancy"))
class SimulatedGoogleAds(_SimulatedAds):
    platform = "simulated_google_ads"
    channel = "google_ads"
    rules = Ads(
        name="Simulated Google Ads",
        budget_kinds=("daily", "lifetime"),
        objectives=("SEARCH", *sorted(GOOGLE_TYPES - {"SEARCH"})),
        day_most=(2, 1),
        month_most=(152, 5),
        audience_fields=frozenset({"locations", "local_places", "ages", "genders"}),
        age_steps=google.AGE_STEPS,
        ad_group_objectives=frozenset({"SEARCH"}),
    )
    _sample_objective = "SEARCH"

    def _new_id(self, account: _AdAccount, kind: str) -> str:
        seed = int(hashlib.sha256(f"{account.ref}|{kind}".encode()).hexdigest()[:8], 16)
        if kind == "account":
            return str(1_000_000_000 + seed % 9_000_000_000)
        n = len(account.campaigns) + 1
        what = "campaigns" if kind == "campaign" else "campaignBudgets"
        return (
            f"customers/{account.platform_id}/{what}/{20_000_000_000 + seed % 1_000_000 * 100 + n}"
        )

    def _error(self, flag: str) -> ConnectorError:
        if flag == "auth_expired":
            status, grpc, code = (
                401,
                "UNAUTHENTICATED",
                {"authenticationError": "OAUTH_TOKEN_EXPIRED"},
            )
        else:
            status, grpc, code = 429, "RESOURCE_EXHAUSTED", {"quotaError": "RESOURCE_EXHAUSTED"}
        body = {
            "error": {
                "code": status,
                "message": "(simulated)",
                "status": grpc,
                "details": [
                    {
                        "@type": GOOGLE_FAILURE,
                        "errors": [{"errorCode": code, "message": "(simulated)"}],
                        "requestId": "sim",
                    }
                ],
            }
        }
        return google.error(_dump(body), status)

    def _account_body(self, a: _AdAccount) -> bytes:
        customer = {
            "resourceName": f"customers/{a.platform_id}",
            "id": a.platform_id,
            "descriptiveName": "Simulated Google Ads account",
            "currencyCode": a.currency,
            "timeZone": a.time_zone,
            "status": "ENABLED",
        }
        return _dump(
            [{"results": [{"customer": customer}], "fieldMask": "customer.id", "requestId": "sim"}]
        )

    def _read_account(self, raw: bytes) -> AdAccountRead:
        return google.customer(raw)

    def _row(self, c: _Campaign, currency: str) -> dict[str, Any]:
        b = c.budget_on(self.today(c.time_zone))
        budget: dict[str, Any] = {"resourceName": c.budget_ref}
        if b.kind == "daily":
            budget |= {
                "amountMicros": str(google.minor_micros(b.amount_minor, currency)),
                "period": "DAILY",
            }
        else:
            budget |= {
                "totalAmountMicros": str(google.minor_micros(b.amount_minor, currency)),
                "period": "CUSTOM_PERIOD",
            }
        return {
            "campaign": {
                "resourceName": c.ref,
                "id": c.ref.rsplit("/", 1)[1],
                "name": c.name,
                "status": {"active": "ENABLED", "paused": "PAUSED", "removed": "REMOVED"}[c.status],
                "startDateTime": f"{c.first_day.isoformat()} 00:00:00",
                "endDateTime": f"{c.last_day.isoformat()} 23:59:59",
            },
            "campaignBudget": budget,
        }

    def _campaigns_body(self, a: _AdAccount) -> bytes:
        results = [self._row(c, a.currency) for c in a.campaigns if c.status != "removed"]
        return _dump([{"results": results, "fieldMask": "campaign.id", "requestId": "sim"}])

    def _read_campaigns(self, raw: bytes, currency: str) -> tuple[AdCampaignRead, ...]:
        return google.campaigns(raw, currency)

    def _spend_body(self, a: _AdAccount, rows: list[tuple[_Campaign, date, int]]) -> bytes:
        results = []
        for c, day, amount in rows:
            impressions, clicks = _impressions(c, day, amount, a.currency)
            results.append(
                {
                    "campaign": {"resourceName": c.ref},
                    "segments": {"date": day.isoformat()},
                    "metrics": {
                        "costMicros": str(google.minor_micros(amount, a.currency)),
                        "impressions": str(impressions),
                        "clicks": str(clicks),
                    },
                }
            )
        return _dump([{"results": results, "fieldMask": "metrics.cost_micros", "requestId": "sim"}])

    def _read_spend(self, raw: bytes, currency: str) -> tuple[SpendDay, ...]:
        return google.spend(raw, currency)

    def _check_new(self, a: _AdAccount, new: ads.Create) -> None:
        if new.objective not in GOOGLE_TYPES:
            raise PermanentError(f"Google takes no advertising channel type {new.objective!r}")
        if new.budget.kind == "lifetime" and new.objective not in GOOGLE_TOTAL_BUDGET:
            raise PermanentError(f"a campaign total budget is not offered for {new.objective}")
        name = ads.tagged(new.name, new.campaign_key)
        if any(c.name == name and c.status != "removed" for c in a.campaigns):
            raise PermanentError("Google Ads refused the request (campaignError)")

    def _created_body(self, c: _Campaign) -> bytes:
        return _dump({"results": [{"resourceName": c.ref}]})

    def _changed_body(self, c: _Campaign) -> bytes:
        return _dump({"results": [{"resourceName": c.budget_ref or c.ref}]})

    def _object_id(self, a: _AdAccount, kind: str) -> str:
        what = {"group": "adGroups", "image": "assets"}.get(kind, "adGroupAds")
        return f"customers/{a.platform_id}/{what}/{30_000_000_000 + a.objects}"

    def _upload_body(self, a: _AdAccount, image: ads.Image, ref: str) -> bytes:
        return _dump({"results": [{"resourceName": ref}]})

    def _read_upload(self, raw: bytes) -> str:
        return google.mutated(raw)[0]

    @staticmethod
    def _constant(place: str) -> str:
        """GeoTargetConstantService as the twin answers it: its own ids, not Google's
        (a country by its code, a state or city as if suggested by its name)."""
        if len(place) == 2:
            return f"geoTargetConstants/{90_000 + (ord(place[0]) - 65) * 26 + ord(place[1]) - 65}"
        digest = int(hashlib.sha256(place.casefold().encode()).hexdigest()[:6], 16)
        return f"geoTargetConstants/{3_000_000 + digest}"

    def _groups_read(self, a: _AdAccount, c: _Campaign) -> tuple[AdGroupRead, ...]:
        status = {"active": "ENABLED", "paused": "PAUSED", "removed": "REMOVED"}
        groups, criteria, located = [], [], []
        places: dict[str, str] = {}
        for g in c.groups:
            groups.append(
                {
                    "adGroup": {
                        "resourceName": g.ref,
                        "id": g.ref.rsplit("/", 1)[1],
                        "name": g.name,
                        "status": status[g.status],
                        "type": google.AD_GROUP_TYPE,
                        "campaign": c.ref,
                    }
                }
            )
            aud = g.audience
            for n, age in enumerate(google.excluded_ages(aud.age_min, aud.age_max)):
                criteria.append(
                    {
                        "adGroupCriterion": {
                            "resourceName": f"{g.ref.replace('adGroups', 'adGroupCriteria')}~{n}",
                            "adGroup": g.ref,
                            "negative": True,
                            "ageRange": {"type": age},
                        }
                    }
                )
            prefix = g.ref.replace("adGroups", "adGroupCriteria")
            for gender in aud.genders:
                criteria.append(
                    {
                        "adGroupCriterion": {
                            "resourceName": f"{prefix}~g{gender}",
                            "adGroup": g.ref,
                            "negative": False,
                            "gender": {"type": google.GENDERS[gender]},
                        }
                    }
                )
            # Locations are the campaign's (one ad group per campaign here).
            located = [
                {
                    "campaignCriterion": {
                        "resourceName": f"{c.ref.replace('campaigns', 'campaignCriteria')}~{x}",
                        "location": {"geoTargetConstant": self._constant(x)},
                    }
                }
                for x in aud.locations
            ]
            places |= {self._constant(x): x for x in aud.locations}

        def stream(results: list[dict[str, Any]]) -> bytes:
            return _dump([{"results": results, "fieldMask": "ad_group.id", "requestId": "sim"}])

        return google.ad_groups(stream(groups), stream(criteria), stream(located), places)


def _major(minor: int, currency: str) -> str:
    """Minor units as a decimal string in currency units, as Meta's Insights write spend."""
    digits = exponent(currency)
    if digits == 0:
        return str(minor)
    text = str(minor).rjust(digits + 1, "0")
    return f"{text[:-digits]}.{text[-digits:]}"
