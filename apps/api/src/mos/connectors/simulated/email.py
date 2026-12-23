"""A simulated email provider (backlog 6.5.5).

The twin stands in for the provider the owner chooses (OD-12; Amazon SES v2 is
recommended), under the platform key ``simulated_email`` and the channel ``email``, so a
campaign can be sent end to end before a sending domain is verified. It serves only the
demo realm, makes no network calls and sends nothing anywhere: messages are kept in the twin's
state, shared by every process (``shared.py``; ``sent`` reads them in tests).

As with SES (read 2026-12-14, docs/ENGINEERING_BACKLOG.md Phase 6): a message goes to one
recipient, so the provider can keep its one-click unsubscribe headers; the provider takes
no idempotency key, so sending the same message twice sends it twice, and the engine must
never send again a message whose outcome is unknown; delivery, bounces and complaints
arrive later as events, tagged with the message's key.

The account's sending domain is ``<account>.mail.simulated.invalid`` (RFC 2606: it never
resolves). The twin refuses a whole batch, before sending anything, when a message lacks
``List-Unsubscribe`` (an HTTPS link, or the local web app's in local runs) or
``List-Unsubscribe-Post: List-Unsubscribe=One-Click`` (RFC 8058), is from another domain,
or carries content other than what the gateway decided on (``content_hash``), or when the
batch is larger than ``max_batch``.

Failure injection, for tests and demos:

- the account reference's last ``:`` part: ``auth_expired`` and ``rate_limited`` refuse
  every batch; ``no_spf``, ``no_dkim`` and ``no_dmarc`` leave that record missing, so the
  domain is not ready;
- the recipient's local part: ``fail+…`` is refused (an unknown mailbox); ``lost+…`` is
  sent but its answer is lost (``unknown``);
- the payload's ``"simulate": "transient"``: the batch raises a transient error after
  sending its first message, so the engine sees nothing and must treat it as unknown.

Events (resource ``email_events``, backlog 6.5.4), for every message the twin took, as SES
publishes them through its event destination: ``delivery`` a second after sending, unless
the recipient's local part is ``bounce+…`` (a permanent bounce), ``soft+…`` (a transient
bounce, the message not delivered) or ``complain+…`` (delivered, then a complaint a minute
later). A message whose answer was lost (``lost+…``) is still delivered, so its event
settles it. Events are read by the day they happened (UTC), the sync window's days, and carry
the message's key, never the address.

Numbers (backlog 6.5.6): the same payload also lists a ``send`` event for each message
taken, and the sync reports, per campaign (the message's ``campaign_ref``, as SES message
tags carry it) and day, how many were sent, delivered, bounced for good, bounced for now
and complained of (``emails_sent``, ``emails_delivered``, ``emails_bounced``,
``emails_soft_bounced``, ``emails_complained``), read from the stored payload. A day with
none of one kind reports 0: the provider counts every message it took. Opens and clicks
are not reported: messages carry no tracking pixel or tracked links.
"""

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Final, Literal

from mos.connectors.ratelimit import BucketSpec
from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    AuthExpiredError,
    CapabilityProfile,
    Email,
    EmailEvent,
    EmailMessage,
    ExecutionResult,
    Health,
    MessageResult,
    ObservationDraft,
    PermanentError,
    RateLimitedError,
    SendingDomain,
    SyncResult,
    SyncWindow,
    TransientError,
    Verification,
)
from mos.connectors.simulated.shared import shared_state

PLATFORM: Final = "simulated_email"
EVENTS: Final = "email_events"
DOMAIN: Final = "mail.simulated.invalid"
ONE_CLICK: Final = "List-Unsubscribe=One-Click"
# HTTPS, as RFC 8058 asks; the local web app (plain HTTP on localhost) in local runs.
LINK_STARTS: Final = ("<https://", "<http://localhost:", "<http://localhost/")
MAX_BATCH: Final = 50
PROFILE_EMAIL: Final = Email(
    name="Simulated email provider",
    max_batch=MAX_BATCH,
    events=("delivery", "bounce", "complaint"),
)


@dataclass(frozen=True)
class Sent:
    """A message the twin took, as a provider would log it."""

    account_ref: str
    key: str
    to: str
    subject: str
    provider_ref: str
    action_request_id: str
    batch: int
    at: datetime
    campaign_ref: str = ""


@dataclass
class _Provider:
    sent: list[Sent] = field(default_factory=list)
    sends: Counter[tuple[str, str]] = field(default_factory=Counter)


def _event(
    sent: Sent,
    kind: Literal["delivery", "bounce", "complaint"],
    after: timedelta,
    bounce_type: Literal["permanent", "transient"] | None = None,
    detail: str | None = None,
) -> EmailEvent:
    digest = hashlib.sha256(f"{sent.provider_ref}|{kind}".encode()).hexdigest()
    return EmailEvent(
        provider_event_id=f"simev_{digest[:24]}",
        message_key=sent.key,
        kind=kind,
        occurred_at=sent.at + after,
        bounce_type=bounce_type,
        detail=detail,
        provider_ref=sent.provider_ref,
    )


def _events(sent: Sent) -> list[EmailEvent]:
    """What the provider reports about one message it took."""
    local = sent.to.partition("@")[0]
    if local.startswith("bounce+"):
        return [_event(sent, "bounce", timedelta(seconds=1), "permanent", "no such mailbox")]
    if local.startswith("soft+"):
        return [_event(sent, "bounce", timedelta(seconds=1), "transient", "the mailbox is full")]
    delivered = _event(sent, "delivery", timedelta(seconds=1))
    if local.startswith("complain+"):
        return [delivered, _event(sent, "complaint", timedelta(minutes=1), None, "abuse")]
    return [delivered]


METRICS: Final = (
    "emails_sent",
    "emails_delivered",
    "emails_bounced",
    "emails_soft_bounced",
    "emails_complained",
)
CAMPAIGN_ENTITY: Final = "email_campaign"


def _metric(event: dict[str, object]) -> str | None:
    kind = event["kind"]
    if kind == "send":
        return "emails_sent"
    if kind == "delivery":
        return "emails_delivered"
    if kind == "complaint":
        return "emails_complained"
    if kind == "bounce":
        return "emails_bounced" if event["bounce_type"] == "permanent" else "emails_soft_bounced"
    return None


def _numbers(raw: bytes) -> list[ObservationDraft]:
    """Each campaign's counts per day, from the stored payload only."""
    counts: Counter[tuple[str, str, str]] = Counter()
    days: set[tuple[str, str]] = set()
    for event in json.loads(raw):
        campaign = str(event["campaign"])
        metric = _metric(event)
        if not campaign or metric is None:
            continue
        day = str(event["at"])[:10]
        days.add((campaign, day))
        counts[(campaign, day, metric)] += 1
    return [
        ObservationDraft(
            metric_key=metric,
            period_start=date.fromisoformat(day),
            period_end=date.fromisoformat(day),
            grain="day",
            value=counts[(campaign, day, metric)],
            channel="email",
            entity_type=CAMPAIGN_ENTITY,
            entity_id=campaign,
        )
        for campaign, day in sorted(days)
        for metric in METRICS
    ]


def _flag(account_ref: str) -> str:
    return account_ref.rsplit(":", 1)[1] if ":" in account_ref else ""


def _label(account_ref: str) -> str:
    base = account_ref.split(":", 1)[0].lower()
    cleaned = "".join(c if c.isalnum() else "-" for c in base).strip("-")
    return cleaned[:40] or "demo"


@shared_state("_provider")
class SimulatedEmail:
    def __init__(self) -> None:
        self._provider = _Provider()
        self.profile = CapabilityProfile(
            platform=PLATFORM,
            version="1",
            channel="email",
            simulated=True,
            sync_resources=(EVENTS,),
            metrics=METRICS,
            actions=("email.send", "email.test_send"),
            # As SES's default sending rate (14 a second once out of the sandbox) allows.
            rate_limit=BucketSpec(capacity=20, refill_per_second=2.0),
            # Events are read often: a bounce or complaint should stop later batches.
            sync_interval_hours=1,
            freshness_sla_hours=6,
            # Events can reach the event destination late; the last two days are read again.
            settlement_days=2,
            email=PROFILE_EMAIL,
        )

    # What the simulated provider holds, for tests.

    def sent(self, account_ref: str | None = None) -> list[Sent]:
        return [s for s in self._provider.sent if account_ref in (None, s.account_ref)]

    def times_sent(self, account_ref: str, key: str) -> int:
        return self._provider.sends[(account_ref, key)]

    def reset(self) -> None:
        self._provider = _Provider()

    def domain_of(self, account_ref: str) -> str:
        return f"{_label(account_ref)}.{DOMAIN}"

    def _demo_only(self, account: Account) -> None:
        if account.realm != "demo":
            raise PermanentError("simulated connectors serve only the demo realm")

    # The connector contract.

    async def verify_connection(self, account: Account) -> Health:
        if account.realm != "demo":
            return Health(False, "simulated connectors serve only the demo realm")
        if _flag(account.account_ref) == "auth_expired":
            return Health(False, "simulated sign-in expired")
        return Health(True, "simulated email provider reachable")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        self._demo_only(account)
        if resource != EVENTS:
            raise PermanentError(f"unknown resource {resource!r}")
        # The window's days, the first to the last, in UTC.
        start = datetime.combine(window.start, time(), UTC)
        end = datetime.combine(window.end + timedelta(days=1), time(), UTC)
        found = [
            e
            for s in self.sent(account.account_ref)
            for e in _events(s)
            if start <= e.occurred_at < end
        ]
        found.sort(key=lambda e: (e.occurred_at, e.provider_event_id))
        campaign_of = {s.key: s.campaign_ref for s in self.sent(account.account_ref)}
        sends = [
            {
                "id": f"simev_send_{s.provider_ref}",
                "message_key": s.key,
                "campaign": s.campaign_ref,
                "kind": "send",
                "bounce_type": None,
                "at": s.at.isoformat(),
            }
            for s in self.sent(account.account_ref)
            if start <= s.at < end
        ]
        listed = sends + [
            {
                "id": e.provider_event_id,
                "message_key": e.message_key,
                "campaign": campaign_of.get(e.message_key, ""),
                "kind": e.kind,
                "bounce_type": e.bounce_type,
                "at": e.occurred_at.isoformat(),
            }
            for e in found
        ]
        listed.sort(key=lambda e: (str(e["at"]), str(e["id"])))
        raw = json.dumps(listed, sort_keys=True, separators=(",", ":")).encode()
        return SyncResult(raw, "application/json", tuple(_numbers(raw)), email_events=tuple(found))

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        raise PermanentError("email goes out in batches of messages, through send")

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        return Verification(result.status == "succeeded", "the provider took the batch")

    async def domain(self, account: Account) -> SendingDomain:
        self._demo_only(account)
        flag = _flag(account.account_ref)
        spf, dkim, dmarc = flag != "no_spf", flag != "no_dkim", flag != "no_dmarc"
        missing = [n for n, ok in (("SPF", spf), ("DKIM", dkim), ("DMARC", dmarc)) if not ok]
        detail = f"{', '.join(missing)} not found for the domain" if missing else "SPF, DKIM, DMARC"
        return SendingDomain(self.domain_of(account.account_ref), spf, dkim, dmarc, detail)

    def _check(self, account: Account, action: ApprovedAction, message: EmailMessage) -> None:
        domain = self.domain_of(account.account_ref)
        approved = {action.payload.get("content_hash"), action.payload.get("content_hash_b")}
        if message.content_hash not in approved - {None}:
            raise PermanentError("a message's content is not what was approved")
        if message.from_address.rpartition("@")[2] != domain:
            raise PermanentError(f"messages are sent from {domain} only")
        link = message.headers.get("List-Unsubscribe", "")
        if not (link.startswith(LINK_STARTS) and link.endswith(">")):
            raise PermanentError("every message needs a List-Unsubscribe HTTPS link")
        if message.headers.get("List-Unsubscribe-Post") != ONE_CLICK:
            raise PermanentError("every message needs one-click unsubscribe (RFC 8058)")

    async def send(
        self, account: Account, action: ApprovedAction, messages: tuple[EmailMessage, ...]
    ) -> tuple[MessageResult, ...]:
        self._demo_only(account)
        flag = _flag(account.account_ref)
        if flag == "auth_expired":
            raise AuthExpiredError("simulated sign-in expired")
        if flag == "rate_limited":
            raise RateLimitedError(30.0)
        if action.action_type == "email.test_send":
            # One copy to the person who asked (not a batch of a campaign).
            if action.batch != 0 or len(messages) != 1:
                raise PermanentError("a test send is one message")
        elif action.action_type != "email.send" or action.batch < 1:
            raise PermanentError("only batches of an allowed email.send are sent")
        if not 0 < len(messages) <= MAX_BATCH:
            raise PermanentError(f"a batch has 1 to {MAX_BATCH} messages")
        for message in messages:
            self._check(account, action, message)
        results: list[MessageResult] = []
        for index, message in enumerate(messages):
            local = message.to.partition("@")[0]
            if local.startswith("fail+"):
                results.append(MessageResult(message.key, "failed", None, "mailbox not found"))
                continue
            self._provider.sends[(account.account_ref, message.key)] += 1
            count = self._provider.sends[(account.account_ref, message.key)]
            digest = hashlib.sha256(
                f"{account.account_ref}|{message.key}|{count}".encode()
            ).hexdigest()
            ref = f"simmail_{digest[:20]}"
            self._provider.sent.append(
                Sent(
                    account.account_ref,
                    message.key,
                    message.to,
                    message.subject,
                    ref,
                    str(action.action_request_id),
                    action.batch,
                    datetime.now(UTC),
                    message.campaign_ref,
                )
            )
            if action.payload.get("simulate") == "transient" and index == 0:
                raise TransientError("the connection dropped after the first message")
            if local.startswith("lost+"):
                results.append(MessageResult(message.key, "unknown", None, "no answer"))
                continue
            results.append(MessageResult(message.key, "sent", ref))
        return tuple(results)
