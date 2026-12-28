"""A simulated WhatsApp Business Platform (Cloud API, backlog 6.6.4).

The twin stands in for the brand's WhatsApp Business Account until the owner connects one,
under the platform key ``simulated_whatsapp`` and the channel ``whatsapp``. It serves only
the demo realm, makes no network calls and keeps everything in this process's memory. It
answers in Meta's own shapes (``mos.connectors.whatsapp_cloud.parse`` reads them), so the
real connector's readers run on it.

Message templates (6.6.1), as the Cloud API keeps them (docs read 2026-12-15, see the
Cloud API README): a template is one name in one language, the name lower-case letters,
digits and ``_``; a second template with the same name and language is refused. Each
account starts with Meta's sample ``hello_world`` (en_US, UTILITY, approved). A submitted
template is ``PENDING``; the next read of the templates finishes its review: approved,
unless its name contains ``rejectme`` (REJECTED, ``INVALID_FORMAT``); a name containing
``pauseme`` is approved and then paused (PAUSED) on the read after.

Messages (6.6.3): each account's number has received two messages from sample customers
(Asha, who asks about fares, and Ravi, who sends STOP), an hour and half an hour before the
account was first used; tests add more with ``receive``. The ``messages`` sync returns them
as Meta's webhook bodies for the window's days. A reply (``whatsapp.reply``) goes to the
action's ``recipient`` as free-form text: refused once the customer's last message is more
than 24 hours old (``131047``, as Meta answers), and longer than 4,096 characters.

Broadcasts (6.6.2): the business is billed in INR with Meta's starting messaging limit
(``TIER_250``; tests change it with ``set_business``). A batch of template messages goes one
message at a time, as the Cloud API takes them: only an approved template of the account in
that language is sent (``132001`` otherwise, ``132015`` paused, ``132016`` disabled); a
number ending in ``0000`` is not on WhatsApp (``131026``); and once the business has
messaged as many customers outside a service window in the last 24 hours as its limit,
each new one is refused (Meta's page does not say how it refuses, so the twin's words are
its own). A message not of the template the broadcast decided on refuses the whole batch.

Failure injection: the account reference's last ``:`` part ``auth_expired`` or
``rate_limited`` refuses every call; ``lost`` makes the template and then loses the answer
(a transient error), so the worker must find it before submitting again; in a batch it
sends the first message, loses its answer (``unknown``) and sends none after it
(``unsent``).

Its state is shared by every process through Redis (``shared.py``), so a read from the API's
sync route sees the templates the connectors worker submitted.
"""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final

from mos.connectors.ratelimit import BucketSpec
from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    AuthExpiredError,
    CapabilityProfile,
    ExecutionResult,
    Health,
    MessageResult,
    PermanentError,
    RateLimitedError,
    SyncResult,
    SyncWindow,
    TemplateMessage,
    TemplateRead,
    TransientError,
    Verification,
    WhatsApp,
    WhatsAppBusinessRead,
)
from mos.connectors.simulated.shared import bare_ref, chosen_ref, shared_state, tenant_ref
from mos.connectors.whatsapp_cloud import parse

PLATFORM: Final = "simulated_whatsapp"
TEMPLATES: Final = "message_templates"
MESSAGES: Final = "messages"
SUBMIT: Final = "whatsapp.template_submit"
REPLY: Final = "whatsapp.reply"
BROADCAST: Final = "whatsapp.broadcast"
SENDABLE: Final = frozenset({"APPROVED", "FLAGGED", "REINSTATED"})
WINDOW: Final = timedelta(hours=24)
PROFILE_WHATSAPP: Final = WhatsApp(name="Simulated WhatsApp Business Platform")
SAMPLE: Final = {"name": "hello_world", "language": "en_US", "category": "UTILITY"}
SAMPLE_COMPONENTS: Final[tuple[dict[str, str], ...]] = (
    {"type": "HEADER", "format": "TEXT", "text": "Hello World"},
    {
        "type": "BODY",
        "text": "Welcome and congratulations!! This message demonstrates your ability to "
        "send a WhatsApp message notification from the Cloud API.",
    },
    {"type": "FOOTER", "text": "WhatsApp Business Platform sample message"},
)
# The sample customers' messages: wa_id, profile name, text, minutes before first use.
SAMPLE_MESSAGES: Final = (
    ("919800000101", "Asha", "Do you have fares to Shimla this weekend?", 60),
    ("919800000102", "Ravi", "STOP", 30),
)
# What Meta reports on a sent template message, by the number's last digits (tests and
# demos): not delivered, with Meta's error; only sent so far; delivered and read at once
# (one ``read`` status, no ``delivered``); delivered then read. Any other is delivered.
UNDELIVERED: Final = {
    "1111": (131049, "This message was not delivered to maintain healthy ecosystem engagement."),
    "2222": (
        131050,
        "Unable to deliver the message. This recipient has chosen to stop receiving"
        " marketing messages on WhatsApp from your business.",
    ),
}
ONLY_SENT: Final = "3333"
READ_AT_ONCE: Final = "9"
READ_LATER: Final = "8"
# Meta's limits on a template's text parts (mos.creative.formats has the same).
_LIMITS: Final = {"HEADER": 60, "BODY": 1_024, "FOOTER": 60}
_MAX_BUTTONS: Final = 10
_BUTTON_TEXT: Final = 25


@dataclass
class _Template:
    id: str
    name: str
    language: str
    category: str
    components: list[dict[str, Any]]
    status: str = "PENDING"
    rejected_reason: str = "NONE"
    reads: int = 0

    def listed(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "language": self.language,
            "category": self.category,
            "status": self.status,
            "components": self.components,
            "rejected_reason": self.rejected_reason,
        }


@dataclass
class _Received:
    id: str
    wa_id: str
    name: str
    text: str
    at: datetime
    # The ad a click-to-WhatsApp chat came from (Meta's ``referral.source_id``).
    ad_ref: str | None = None


def _message(m: _Received) -> dict[str, Any]:
    """A received message as the webhook carries it; one sent from a chat ad has Meta's
    ``referral`` (Click-to-WhatsApp ads docs: source_type "ad", the ad's id, a click id)."""
    out: dict[str, Any] = {
        "from": m.wa_id,
        "id": m.id,
        "timestamp": str(int(m.at.timestamp())),
        "type": "text",
        "text": {"body": m.text},
    }
    if m.ad_ref is not None:
        out["referral"] = {
            "source_url": "https://fb.me/ad",
            "source_id": m.ad_ref,
            "source_type": "ad",
            "headline": "Chat with us",
            "body": "",
            "media_type": "image",
            "ctwa_clid": f"clid-{m.id}",
        }
    return out


@dataclass
class _Sent:
    id: str
    to: str
    text: str
    context: str | None
    key: str
    # A broadcast's template (its name), or None for a reply.
    template: str | None = None
    at: datetime = field(default_factory=lambda: datetime.now(UTC))
    # The template's category when it went (Meta prices by it).
    category: str | None = None
    # Sent while the customer had no service window open: counts toward the limit.
    outside: bool = False


@dataclass
class _Business:
    phone_number_id: str
    templates: list[_Template] = field(default_factory=list)
    submitted: int = 0
    received: list[_Received] = field(default_factory=list)
    sent: list[_Sent] = field(default_factory=list)
    currency: str = "INR"
    limit: str = "TIER_250"
    # Made by a test helper before the account was first used (under its bare Account ID):
    # the first tenant to use that Account ID takes it over. Never set otherwise.
    pending: bool = False


def _reply_key(action: ApprovedAction) -> str:
    """Which reply a message is: every attempt of one reply is its own request (and key)."""
    return str(action.payload.get("reply_id") or action.idempotency_key)


def _flag(account_ref: str) -> str:
    return account_ref.rsplit(":", 1)[1] if ":" in account_ref else ""


def _check(components: list[dict[str, Any]]) -> None:
    kinds = [str(c.get("type", "")).upper() for c in components]
    if kinds.count("BODY") != 1:
        raise PermanentError("a template has one body")
    for part in components:
        kind = str(part.get("type", "")).upper()
        if kind in _LIMITS:
            text = str(part.get("text") or "")
            if not text.strip():
                raise PermanentError(f"the {kind.lower()} has no text")
            if len(text) > _LIMITS[kind]:
                raise PermanentError(f"the {kind.lower()} takes {_LIMITS[kind]} characters")
            if "{{" in text:
                raise PermanentError("variables need examples; the product sends none")
        elif kind == "BUTTONS":
            buttons = part.get("buttons") or []
            if len(buttons) > _MAX_BUTTONS:
                raise PermanentError(f"at most {_MAX_BUTTONS} buttons")
            if any(len(str(b.get("text") or "")) > _BUTTON_TEXT for b in buttons):
                raise PermanentError(f"a button's text takes {_BUTTON_TEXT} characters")
        else:
            raise PermanentError(f"unknown component {kind!r}")


@shared_state("_accounts", "_ids", edits=("reset", "receive", "set_business", "delete"))
class SimulatedWhatsApp:
    def __init__(self) -> None:
        self._accounts: dict[str, _Business] = {}
        self._ids = 7_100_000_000_000_000
        self.profile = CapabilityProfile(
            platform=PLATFORM,
            version="1",
            channel="whatsapp",
            simulated=True,
            sync_resources=(TEMPLATES, MESSAGES),
            metrics=(),
            actions=(SUBMIT, REPLY, BROADCAST),
            # Meta's business management calls are limited per business; this is well inside.
            rate_limit=BucketSpec(capacity=20, refill_per_second=1.0),
            # Template reviews usually finish within minutes; read them often.
            sync_interval_hours=1,
            freshness_sla_hours=6,
            whatsapp=PROFILE_WHATSAPP,
        )

    # What the simulated business holds, for tests.

    def _business(self, account_ref: str) -> _Business:
        """The business of an account, by its tenant_ref (or, from a test helper, by
        whatever ``_chosen`` gave)."""
        found = self._accounts.get(account_ref)
        bare = bare_ref(account_ref)
        if found is None and bare != account_ref:
            early = self._accounts.get(bare)
            if early is not None and early.pending:
                found = self._accounts.pop(bare)
                found.pending = False
                self._accounts[account_ref] = found
        if found is None:
            found = _Business(phone_number_id=str(self._next_id()))
            sample = _Template(
                str(self._next_id()),
                str(SAMPLE["name"]),
                str(SAMPLE["language"]),
                str(SAMPLE["category"]),
                [dict(c) for c in SAMPLE_COMPONENTS],
                status="APPROVED",
            )
            found.templates.append(sample)
            # The samples' ids depend on the account only, so a read from another process
            # finds the same messages (the inbox keeps each message once).
            now = datetime.now(UTC).replace(microsecond=0)
            seed = hashlib.sha256(account_ref.encode()).hexdigest()[:16].upper()
            for n, (wa_id, name, text, ago) in enumerate(SAMPLE_MESSAGES, start=1):
                found.received.append(
                    _Received(
                        f"wamid.SAMPLE{seed}{n}", wa_id, name, text, now - timedelta(minutes=ago)
                    )
                )
            self._accounts[account_ref] = found
        return found

    def _chosen(self, account_ref: str) -> _Business:
        """The business a test helper means: a tenant_ref, or the latest account of a bare
        Account ID (shared.chosen_ref); one not used yet waits under the bare ID."""
        stored = chosen_ref(self._accounts, account_ref)
        if stored is not None:
            return self._business(stored)
        new = account_ref not in self._accounts
        found = self._business(account_ref)
        if new and bare_ref(account_ref) == account_ref:
            found.pending = True
        return found

    def _wamid(self) -> str:
        return f"wamid.SIM{self._next_id()}"

    def receive(
        self,
        account_ref: str,
        wa_id: str,
        name: str,
        text: str,
        at: datetime | None = None,
        *,
        ad_ref: str | None = None,
    ) -> str:
        """A customer sends the number a message (tests and demos); ``ad_ref``: sent by
        tapping that click-to-WhatsApp ad."""
        message = _Received(self._wamid(), wa_id, name, text, at or datetime.now(UTC), ad_ref)
        self._chosen(account_ref).received.append(message)
        return message.id

    def sent(self, account_ref: str) -> list[_Sent]:
        return list(self._chosen(account_ref).sent)

    def set_business(
        self, account_ref: str, *, limit: str | None = None, currency: str | None = None
    ) -> None:
        """As Meta raising the messaging limit, or a business billed in another currency."""
        business = self._chosen(account_ref)
        business.limit = limit or business.limit
        business.currency = currency or business.currency

    def submissions(self, account_ref: str) -> int:
        return self._chosen(account_ref).submitted

    def statuses(self, account_ref: str) -> dict[str, str]:
        return {t.name: t.status for t in self._chosen(account_ref).templates}

    def delete(self, account_ref: str, name: str) -> None:
        """As a person deleting it in WhatsApp Manager."""
        business = self._chosen(account_ref)
        business.templates = [t for t in business.templates if t.name != name]

    def reset(self) -> None:
        self._accounts = {}

    def _open(self, account: Account) -> _Business:
        if account.realm != "demo":
            raise PermanentError("simulated connectors serve only the demo realm")
        flag = _flag(account.account_ref)
        if flag == "auth_expired":
            raise AuthExpiredError("simulated sign-in expired")
        if flag == "rate_limited":
            raise RateLimitedError(60)
        return self._business(tenant_ref(account))

    def _review(self, business: _Business) -> None:
        """Each read moves pending templates to their review outcome, as Meta does."""
        for t in business.templates:
            t.reads += 1
            if t.status == "PENDING":
                if "rejectme" in t.name:
                    t.status, t.rejected_reason = "REJECTED", "INVALID_FORMAT"
                else:
                    t.status = "APPROVED"
            elif t.status == "APPROVED" and "pauseme" in t.name and t.reads > 2:
                t.status = "PAUSED"

    def _listing(self, business: _Business) -> bytes:
        body = {"data": [t.listed() for t in business.templates], "paging": {}}
        return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()

    # The connector contract.

    def _next_id(self) -> int:
        # A plain number, so the state is shared between processes (shared.py).
        self._ids += 1
        return self._ids

    async def verify_connection(self, account: Account) -> Health:
        if account.realm != "demo":
            return Health(False, "simulated connectors serve only the demo realm")
        if _flag(account.account_ref) == "auth_expired":
            return Health(False, "simulated sign-in expired")
        return Health(True, "simulated WhatsApp Business Account reachable")

    async def templates(self, account: Account) -> tuple[TemplateRead, ...]:
        business = self._open(account)
        self._review(business)
        return parse.templates(self._listing(business))

    @staticmethod
    def _pricing(sent: _Sent) -> dict[str, Any]:
        if sent.template is None:
            kind, category = "free_customer_service", "service"
        else:
            category = (sent.category or "MARKETING").lower()
            free = category == "utility" and not sent.outside
            kind = "free_customer_service" if free else "regular"
        return {
            "billable": kind == "regular",
            "pricing_model": "PMP",
            "type": kind,
            "category": category,
        }

    def _statuses(self, sent: _Sent) -> list[dict[str, Any]]:
        """What Meta reports on one message it took, as status objects."""

        def status(word: str, seconds: int, *, priced: bool = False) -> dict[str, Any]:
            out: dict[str, Any] = {
                "id": sent.id,
                "status": word,
                "timestamp": str(int((sent.at + timedelta(seconds=seconds)).timestamp())),
                "recipient_id": sent.to,
            }
            if sent.template is not None:
                out["biz_opaque_callback_data"] = sent.key
            if priced:
                out["pricing"] = self._pricing(sent)
            return out

        failure = next((v for k, v in UNDELIVERED.items() if sent.to.endswith(k)), None)
        if sent.template is not None and failure is not None:
            code, title = failure
            failed = status("failed", 1)
            failed["errors"] = [
                {
                    "code": code,
                    "title": title,
                    "message": title,
                    "error_data": {"details": title},
                }
            ]
            return [failed]
        if sent.template is not None and sent.to.endswith(ONLY_SENT):
            return [status("sent", 1)]
        if sent.template is not None and sent.to.endswith(READ_AT_ONCE):
            return [status("sent", 1), status("read", 3, priced=True)]
        out = [status("sent", 1), status("delivered", 2, priced=True)]
        if sent.template is not None and sent.to.endswith(READ_LATER):
            out.append(status("read", 60))
        return out

    def _status_bodies(self, business: _Business, first: date, last: date) -> list[Any]:
        bodies: list[Any] = []
        for sent in business.sent:
            for s in self._statuses(sent):
                at = datetime.fromtimestamp(int(s["timestamp"]), UTC)
                if not first <= at.date() <= last:
                    continue
                bodies.append(
                    {
                        "object": "whatsapp_business_account",
                        "entry": [
                            {
                                "id": business.phone_number_id,
                                "changes": [
                                    {
                                        "field": "messages",
                                        "value": {
                                            "messaging_product": "whatsapp",
                                            "metadata": {
                                                "display_phone_number": "15550000000",
                                                "phone_number_id": business.phone_number_id,
                                            },
                                            "statuses": [s],
                                        },
                                    }
                                ],
                            }
                        ],
                    }
                )
        return bodies

    def _webhooks(self, business: _Business, first: date, last: date) -> bytes:
        """The window's messages as Meta's webhook bodies, one body per message, then the
        status updates of the messages the number sent, one body each."""
        bodies = [
            {
                "object": "whatsapp_business_account",
                "entry": [
                    {
                        "id": business.phone_number_id,
                        "changes": [
                            {
                                "field": "messages",
                                "value": {
                                    "messaging_product": "whatsapp",
                                    "metadata": {
                                        "display_phone_number": "15550000000",
                                        "phone_number_id": business.phone_number_id,
                                    },
                                    "contacts": [{"profile": {"name": m.name}, "wa_id": m.wa_id}],
                                    "messages": [_message(m)],
                                },
                            }
                        ],
                    }
                ],
            }
            for m in business.received
            if first <= m.at.astimezone(UTC).date() <= last
        ]
        bodies += self._status_bodies(business, first, last)
        return json.dumps(bodies, sort_keys=True, separators=(",", ":")).encode()

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        business = self._open(account)
        if resource == MESSAGES:
            raw = self._webhooks(business, window.start, window.end)
            return SyncResult(
                raw,
                "application/json",
                (),
                whatsapp_messages=parse.inbound(raw),
                whatsapp_statuses=parse.statuses(raw),
            )
        if resource != TEMPLATES:
            raise PermanentError(f"unknown resource {resource!r}")
        self._review(business)
        raw = self._listing(business)
        return SyncResult(raw, "application/json", (), whatsapp_templates=parse.templates(raw))

    async def business(self, account: Account) -> WhatsAppBusinessRead:
        business = self._open(account)
        body = {
            "id": business.phone_number_id,
            "name": "Simulated business",
            "currency": business.currency,
            "whatsapp_business_manager_messaging_limit": business.limit,
        }
        return parse.business(json.dumps(body).encode())

    def _open_window(self, business: _Business, wa_id: str, now: datetime) -> bool:
        return any(m.wa_id == wa_id and now - m.at <= WINDOW for m in business.received)

    def _reached(self, business: _Business, to: str, now: datetime) -> bool:
        """Whether a template to ``to`` would message one customer more outside a service
        window than the business may in a moving 24 hours."""
        limit = parse.messaging_limit(business.limit)
        if limit is None or self._open_window(business, to, now):
            return False
        recent = {m.to for m in business.sent if m.outside and now - m.at < WINDOW}
        return to not in recent and len(recent) >= limit

    def _one(self, business: _Business, message: TemplateMessage, now: datetime) -> MessageResult:
        made = next(
            (
                t
                for t in business.templates
                if t.name == message.template_name and t.language == message.language
            ),
            None,
        )
        if made is None or made.status not in SENDABLE | {"PAUSED", "DISABLED"}:
            error = "(132001) Template name does not exist in the translation"
            return MessageResult(message.key, "failed", None, error)
        if made.status == "PAUSED":
            return MessageResult(message.key, "failed", None, "(132015) Template is paused")
        if made.status == "DISABLED":
            return MessageResult(message.key, "failed", None, "(132016) Template is disabled")
        if not (message.to.isdigit() and 8 <= len(message.to) <= 15):
            return MessageResult(message.key, "failed", None, "(131009) the number is not valid")
        if message.to.endswith("0000"):
            error = "(131026) Message undeliverable: the number is not on WhatsApp"
            return MessageResult(message.key, "failed", None, error)
        if self._reached(business, message.to, now):
            error = f"(simulated) the messaging limit {business.limit} is reached"
            return MessageResult(message.key, "failed", None, error)
        body = parse.text_of(made.components)["body"]
        sent = _Sent(
            self._wamid(),
            message.to,
            str(body),
            None,
            message.key,
            template=made.name,
            at=now,
            category=made.category,
            outside=not self._open_window(business, message.to, now),
        )
        business.sent.append(sent)
        answer = json.dumps({"messaging_product": "whatsapp", "messages": [{"id": sent.id}]})
        return MessageResult(message.key, "sent", parse.sent_id(answer.encode()))

    async def send_templates(
        self, account: Account, action: ApprovedAction, messages: tuple[TemplateMessage, ...]
    ) -> tuple[MessageResult, ...]:
        if action.action_type != BROADCAST or action.batch < 1:
            raise PermanentError("template messages go only as a batch of a broadcast")
        business = self._open(account)
        if len(messages) > PROFILE_WHATSAPP.max_batch:
            raise PermanentError(f"a batch takes at most {PROFILE_WHATSAPP.max_batch} messages")
        name, language = action.payload.get("template_name"), action.payload.get("language")
        if any(m.template_name != name or m.language != language for m in messages):
            raise PermanentError("a message is not the template the broadcast decided on")
        for m in messages:
            parse.template_message(m.to, m.template_name, m.language, m.key)
        lost = _flag(account.account_ref) == "lost"
        out: list[MessageResult] = []
        stopped = False
        for message in messages:
            if stopped:
                # The real connector stops at a lost answer: the rest wait for a later batch.
                out.append(MessageResult(message.key, "unsent", None, "the batch stopped"))
                continue
            result = self._one(business, message, datetime.now(UTC))
            if lost and result.status == "sent":
                result = MessageResult(message.key, "unknown", None, "simulated timeout")
                stopped = True
            out.append(result)
        return tuple(out)

    def _reply(
        self, account: Account, business: _Business, action: ApprovedAction
    ) -> ExecutionResult:
        to = (action.recipient or "").lstrip("+")
        if not to:
            raise PermanentError("a reply names its recipient")
        body = str(action.payload.get("text") or "")
        if not body.strip():
            raise PermanentError("a reply has text")
        if len(body) > parse.MAX_TEXT:
            raise PermanentError(f"a text message takes {parse.MAX_TEXT} characters")
        last = max((m.at for m in business.received if m.wa_id == to), default=None)
        if last is None or datetime.now(UTC) - last > WINDOW:
            raise PermanentError(
                "(131047) Re-engagement message: more than 24 hours have passed since the "
                "customer last replied"
            )
        context = str(action.payload.get("comment_ref") or "") or None
        made = _Sent(self._wamid(), to, body, context, _reply_key(action))
        business.sent.append(made)
        if _flag(account.account_ref) == "lost":
            raise TransientError("simulated timeout after the message was accepted")
        answer = {
            "messaging_product": "whatsapp",
            "contacts": [{"input": to, "wa_id": to}],
            "messages": [{"id": made.id}],
        }
        return ExecutionResult("succeeded", made.id, json.dumps(answer).encode())

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        if action.action_type == REPLY:
            return self._reply(account, self._open(account), action)
        if action.action_type != SUBMIT:
            raise PermanentError(f"{action.action_type} is not built for the twin yet")
        business = self._open(account)
        payload = action.payload
        name, language = str(payload.get("name", "")), str(payload.get("language", ""))
        category = str(payload.get("category", ""))
        components = [dict(c) for c in payload.get("components") or []]
        if not parse.NAME.match(name):
            raise PermanentError("a template name is lower-case letters, digits and _")
        if not parse.LANGUAGE.match(language):
            raise PermanentError(f"unknown language {language!r}")
        if category not in ("MARKETING", "UTILITY"):
            raise PermanentError(f"unknown category {category!r}")
        _check(components)
        if any(t.name == name and t.language == language for t in business.templates):
            raise PermanentError(f"a template named {name} in {language} exists (2388024)")
        made = _Template(str(self._next_id()), name, language, category, components)
        business.templates.append(made)
        business.submitted += 1
        if _flag(account.account_ref) == "lost":
            raise TransientError("simulated timeout after the template was made")
        raw = json.dumps({"id": made.id, "status": made.status, "category": category}).encode()
        return ExecutionResult("succeeded", made.id, raw)

    async def find_made(self, account: Account, action: ApprovedAction) -> ExecutionResult | None:
        business = self._open(account)
        if action.action_type == REPLY:
            # Meta keeps no idempotency key; the real connector finds a reply by the reply id
            # it sends as biz_opaque_callback_data, which the status webhooks carry back.
            sent = next((m for m in business.sent if m.key == _reply_key(action)), None)
            if sent is None:
                return None
            found = json.dumps({"messages": [{"id": sent.id}]}).encode()
            return ExecutionResult("succeeded", sent.id, found)
        name, language = action.payload.get("name"), action.payload.get("language")
        for t in business.templates:
            if t.name == name and t.language == language:
                raw = json.dumps({"id": t.id, "status": t.status, "category": t.category})
                return ExecutionResult("succeeded", t.id, raw.encode())
        return None

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        business = self._open(account)
        if action.action_type == REPLY:
            if any(m.id == result.platform_ref for m in business.sent):
                return Verification(True, "Meta accepted the message; delivery comes later")
            return Verification(False, "the message is not in the account")
        made = next((t for t in business.templates if t.id == result.platform_ref), None)
        if made is None:
            return Verification(False, "the template is not in the account")
        return Verification(True, "Meta has the template; its review comes with the sync")
