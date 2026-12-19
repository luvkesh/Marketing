"""Notices from the platform itself to a customer's team (backlog I.1.3): the daily
approval digest by email.

The owner decided (2026-12-19) that the product sends these from its own sender, not from
each business's accounts, so a business with no email provider connected still gets its
digest. So this is not a brand's integration account: there is one sender for the whole
deployment, set by the operator (``MOS_NOTICE_EMAIL_FROM`` and its region), and no
credential in the vault (Amazon SES is called with the process's own AWS role).

It is reached only through the Action Gateway: the connector worker (``send_notice``)
redeems an execution token for an allowed ``notify.approval_digest`` and gives the notice
here once. The words come from the approved action's own payload, so what goes out is what
the gateway decided on. The person's address is given for the one call and is never part of
the request or the audit log.

SES takes no idempotency key, so a notice is sent once and its outcome recorded: an error
after the request may have reached SES makes it ``unknown``, never sent again. The client
never retries a send. Local and CI runs use ``RecordedNotices``, which sends nothing and
keeps what it was given for tests; it is refused in staging and production.
"""

import asyncio
from dataclasses import dataclass
from email.utils import formataddr
from typing import Any, Final, Protocol

from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    EndpointConnectionError,
    NoCredentialsError,
)

from mos.connectors.amazon_ses import AwsClients, Clients
from mos.connectors.sdk import ApprovedAction, MessageResult, PermanentError, RateLimitedError

ACTION: Final = "notify.approval_digest"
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
    if action.action_type != ACTION or action.batch:
        raise PermanentError(f"only an allowed {ACTION} is sent as a notice")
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


class RecordedNotices:
    """Local and CI: sends nothing and keeps what it was given, newest last. A recipient
    at ``refused.example.test`` is refused, as a provider would refuse one."""

    name = "Recorded (nothing is sent)"
    KEEP: Final = 200

    def __init__(self) -> None:
        self.sent: list[Notice] = []

    async def send(self, action: ApprovedAction) -> MessageResult:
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
