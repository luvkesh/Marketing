"""Notices from the platform itself to a customer's team (backlog I.1.3): the daily
approval digest by email, and The Daily Grow (the brand's morning page) by email to a member
of the team who asked for it.

The owner decided (2026-12-19) that the product sends these from its own sender, not from
each business's accounts, so a business with no email provider connected still gets its
digest. So this is not a brand's integration account: there is one sender for the whole
deployment, set by the operator (``MOS_NOTICE_EMAIL_FROM`` and its region), and no
credential in the vault (Amazon SES is called with the process's own AWS role).

It is reached only through the Action Gateway: the connector worker (``send_notice``)
redeems an execution token for an allowed ``email.approval_digest`` or
``email.daily_grow`` and gives the notice
here once. The words come from the approved action's own payload, so what goes out is what
the gateway decided on. The person's address is given for the one call and is never part of
the request or the audit log.

SES takes no idempotency key, so a notice is sent once and its outcome recorded: an error
after the request may have reached SES makes it ``unknown``, never sent again. The client
never retries a send. Local and CI runs use ``RecordedNotices``, which sends nothing and
keeps what it was given for tests; it is refused in staging and production.
"""

import asyncio
import re
from dataclasses import dataclass
from email.utils import formataddr
from typing import Any, Final, Protocol

import httpx
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    EndpointConnectionError,
    NoCredentialsError,
)

from mos.connectors.amazon_ses import AwsClients, Clients
from mos.connectors.meta_api import raise_for
from mos.connectors.oauth import GRAPH
from mos.connectors.sdk import (
    ApprovedAction,
    AuthExpiredError,
    MessageResult,
    PermanentError,
    RateLimitedError,
    TransientError,
)

ACTION: Final = "email.approval_digest"
# The same digest as one WhatsApp template message (backlog I.1.4).
WHATSAPP_ACTION: Final = "whatsapp.approval_digest"
# The Daily Grow, the brand's morning page, by email to a member of the team who asked for it.
DAILY_ACTION: Final = "email.daily_grow"
EMAIL_ACTIONS: Final = frozenset({ACTION, DAILY_ACTION})
ACTIONS: Final = frozenset({*EMAIL_ACTIONS, WHATSAPP_ACTION})
# A phone number with its country code: "+" and 8 to 15 digits (E.164).
PHONE: Final = re.compile(r"^\+[1-9]\d{7,14}$")
# What the template's button adds to the web address: "<organization id>.<brand id>".
_TARGET: Final = re.compile(r"^[0-9a-f-]{36}\.[0-9a-f-]{36}$")
MAX_BRAND: Final = 60
MAX_SUBJECT: Final = 200
MAX_TEXT: Final = 20_000
# SES refusals that say "later", not "never".
_THROTTLED: Final = frozenset({"TooManyRequestsException", "LimitExceededException"})
THROTTLE_WAIT: Final = 60.0
UNREACHABLE_WAIT: Final = 120.0


@dataclass(frozen=True)
class Notice:
    """One notice to one person, built from the approved action."""

    key: str
    to: str
    subject: str
    text: str


def notice_of(action: ApprovedAction) -> Notice:
    """The notice an approved action is, or ``PermanentError`` when it is not one."""
    if action.action_type not in EMAIL_ACTIONS or action.batch:
        raise PermanentError("only an allowed notice action is sent as a notice")
    to = action.recipient or ""
    if "@" not in to or any(c.isspace() for c in to) or len(to) > 320:
        raise PermanentError("a notice needs the person's email address")
    subject, text = action.payload.get("subject"), action.payload.get("text")
    if not isinstance(subject, str) or not isinstance(text, str):
        raise PermanentError("a notice needs a subject and a text")
    if not subject.strip() or "\n" in subject or "\r" in subject or len(subject) > MAX_SUBJECT:
        raise PermanentError(f"a subject is one line of at most {MAX_SUBJECT} characters")
    if not text.strip() or len(text) > MAX_TEXT:
        raise PermanentError(f"a text has 1 to {MAX_TEXT} characters")
    return Notice(action.idempotency_key, to, subject, text)


@dataclass(frozen=True)
class WhatsAppNotice:
    """One WhatsApp digest to one person: how many requests wait, at which brand, and what
    the button opens. It carries no request content, so a mistyped number learns only a
    brand's name and a count."""

    key: str
    to: str
    count: int
    brand: str
    target: str


def whatsapp_notice_of(action: ApprovedAction) -> WhatsAppNotice:
    if action.action_type != WHATSAPP_ACTION or action.batch:
        raise PermanentError(f"only an allowed {WHATSAPP_ACTION} is sent as a WhatsApp notice")
    to = action.recipient or ""
    if not PHONE.fullmatch(to):
        raise PermanentError("a WhatsApp notice needs the person's number with its country code")
    count, brand, target = (action.payload.get(k) for k in ("count", "brand", "target"))
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        raise PermanentError("a WhatsApp notice needs how many requests wait")
    if not isinstance(brand, str) or not brand.strip() or len(brand) > MAX_BRAND:
        raise PermanentError(f"a brand name has 1 to {MAX_BRAND} characters")
    if not isinstance(target, str) or not _TARGET.fullmatch(target):
        raise PermanentError("a WhatsApp notice needs what its button opens")
    # Meta refuses a parameter with a new line, a tab or more than four spaces in a row.
    return WhatsAppNotice(action.idempotency_key, to, count, " ".join(brand.split()), target)


class NoticeSender(Protocol):
    name: str

    async def send(self, action: ApprovedAction) -> MessageResult:
        """Sends the approved notice once. Raises ``RateLimitedError`` when nothing was
        sent and a later try may work, ``PermanentError`` when it can never be sent."""
        ...


@dataclass(frozen=True)
class SesSender:
    """Where notices come from: a verified address in the deployment's own Amazon SES."""

    region: str
    from_address: str
    from_name: str
    configuration_set: str | None = None


class SesNotices:
    """Notices by Amazon SES (API v2 ``SendEmail``, as the Amazon SES connector calls it;
    README.md lists the pages)."""

    name = "Amazon SES"

    def __init__(self, sender: SesSender, clients: Clients | None = None) -> None:
        self._sender = sender
        self._clients = clients or AwsClients()

    def _request(self, notice: Notice) -> dict[str, Any]:
        sender = self._sender
        request: dict[str, Any] = {
            "FromEmailAddress": formataddr((sender.from_name, sender.from_address), "utf-8"),
            "Destination": {"ToAddresses": [notice.to]},
            "Content": {
                "Simple": {
                    "Subject": {"Data": notice.subject, "Charset": "UTF-8"},
                    "Body": {"Text": {"Data": notice.text, "Charset": "UTF-8"}},
                }
            },
        }
        if sender.configuration_set:
            request["ConfigurationSetName"] = sender.configuration_set
        return request

    async def send(self, action: ApprovedAction) -> MessageResult:
        notice = notice_of(action)
        ses = self._clients.sesv2(self._sender.region)
        try:
            answer = await asyncio.to_thread(ses.send_email, **self._request(notice))
        except (EndpointConnectionError, ConnectTimeoutError):
            # The request never reached SES.
            raise RateLimitedError(UNREACHABLE_WAIT) from None
        except NoCredentialsError:
            raise PermanentError("no AWS credentials in this deployment") from None
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in _THROTTLED:
                raise RateLimitedError(THROTTLE_WAIT) from None
            # SES answered and refused: nothing went.
            return MessageResult(notice.key, "failed", None, f"Amazon SES refused it: {code}")
        except BotoCoreError as exc:
            # A timeout or a broken connection after the request left: it may have gone.
            return MessageResult(notice.key, "unknown", None, f"no answer: {type(exc).__name__}")
        return MessageResult(notice.key, "sent", str(answer.get("MessageId") or "") or None)


@dataclass(frozen=True)
class WhatsAppSender:
    """The product's own WhatsApp number and the approved template the digest is sent
    with. The token is a system user's, given to the process as a secret setting."""

    phone_number_id: str
    token: str
    template: str
    language: str


class WhatsAppNotices:
    """The digest as one template message by the WhatsApp Cloud API
    (``POST /{phone-number-id}/messages``; README.md lists the pages). Not yet run against
    Meta: it waits for the product's own number and an approved template."""

    name = "WhatsApp Cloud API"

    def __init__(self, sender: WhatsAppSender, http: httpx.AsyncClient | None = None) -> None:
        self._sender = sender
        self._http = http

    def request(self, notice: WhatsAppNotice) -> dict[str, Any]:
        sender = self._sender
        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": notice.to.removeprefix("+"),
            "type": "template",
            "template": {
                "name": sender.template,
                "language": {"code": sender.language},
                "components": [
                    {
                        "type": "body",
                        "parameters": [
                            {"type": "text", "parameter_name": "count", "text": str(notice.count)},
                            {"type": "text", "parameter_name": "brand", "text": notice.brand},
                        ],
                    },
                    {
                        "type": "button",
                        "sub_type": "url",
                        "index": "0",
                        "parameters": [{"type": "text", "text": notice.target}],
                    },
                ],
            },
        }

    async def send(self, action: ApprovedAction) -> MessageResult:
        notice = whatsapp_notice_of(action)
        http = self._http or httpx.AsyncClient(timeout=30.0, follow_redirects=False)
        url = f"{GRAPH}/{self._sender.phone_number_id}/messages"
        headers = {"Authorization": f"Bearer {self._sender.token}"}
        try:
            try:
                response = await http.post(url, json=self.request(notice), headers=headers)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                # The request never reached Meta.
                raise RateLimitedError(UNREACHABLE_WAIT) from None
            except httpx.HTTPError as exc:
                # It may have gone: never sent again.
                return MessageResult(
                    notice.key, "unknown", None, f"no answer: {type(exc).__name__}"
                )
        finally:
            if self._http is None:
                await http.aclose()
        try:
            raise_for(response, "WhatsApp", "send a template message")
        except RateLimitedError:
            raise
        except TransientError as exc:
            # Meta answered with an error it calls temporary: nothing was accepted.
            raise RateLimitedError(UNREACHABLE_WAIT) from exc
        except (AuthExpiredError, PermanentError) as exc:
            return MessageResult(notice.key, "failed", None, str(exc)[:300])
        try:
            ref = str(response.json()["messages"][0]["id"])
        except (ValueError, KeyError, IndexError, TypeError):
            return MessageResult(notice.key, "unknown", None, "the answer named no message")
        # Accepted only: delivery is told by a status webhook, which is not read yet.
        return MessageResult(notice.key, "sent", ref)


class RecordedNotices:
    """Local and CI: sends nothing and keeps what it was given, newest last. A recipient
    at ``refused.example.test`` is refused, as a provider would refuse one, and so is a
    number that ends in 0000."""

    name = "Recorded (nothing is sent)"
    KEEP: Final = 200

    def __init__(self) -> None:
        self.sent: list[Notice] = []
        self.whatsapp: list[WhatsAppNotice] = []

    async def send(self, action: ApprovedAction) -> MessageResult:
        if action.action_type == WHATSAPP_ACTION:
            message = whatsapp_notice_of(action)
            if message.to.endswith("0000"):
                return MessageResult(message.key, "failed", None, "the provider refused the number")
            self.whatsapp.append(message)
            del self.whatsapp[: -self.KEEP]
            return MessageResult(message.key, "sent", f"recorded-wa-{len(self.whatsapp)}")
        notice = notice_of(action)
        if notice.to.endswith("@refused.example.test"):
            return MessageResult(notice.key, "failed", None, "the provider refused the address")
        self.sent.append(notice)
        del self.sent[: -self.KEEP]
        return MessageResult(notice.key, "sent", f"recorded-{len(self.sent)}")


_RECORDED: Final = RecordedNotices()


def recorded() -> RecordedNotices:
    """The process's recorded notices (tests read them)."""
    return _RECORDED


def sender_for(environment: str, ses: SesSender | None) -> NoticeSender | None:
    """The deployment's notice sender, or None when none is set up (nothing is sent and
    the digest says so)."""
    if ses is not None:
        return SesNotices(ses)
    if environment in {"staging", "production"}:
        return None
    return _RECORDED


def whatsapp_sender_for(environment: str, whatsapp: WhatsAppSender | None) -> NoticeSender | None:
    """The deployment's WhatsApp notice sender, or None when the product has no number of
    its own set up. Local and CI record instead."""
    if whatsapp is not None:
        return WhatsAppNotices(whatsapp)
    if environment in {"staging", "production"}:
        return None
    return _RECORDED
