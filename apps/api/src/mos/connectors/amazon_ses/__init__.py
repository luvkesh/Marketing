"""Amazon SES (API v2) as a brand's email provider (backlog 6.5.5, OD-12).

Built from the AWS pages listed in README.md (read 2026-12-17) and the SES v2 service
model botocore ships (field names). It serves only the live realm and sends nothing until
the owner's AWS account is set up (README.md, "What the owner sets up").

The account. ``account_ref`` is ``<region>:<sending domain>:<configuration set>``, for
example ``ap-south-1:mail.example.com:example-marketing``. Calls are made with the AWS
credentials of the process (its IAM role): nothing is stored in the vault and agents never
reach it. The domain identity and the configuration set must both carry the tag
``mos-organization`` with the organization's id, which the connector checks before it
reads or sends, so one organization cannot send as, or read the events of, another's
domain in a shared AWS account. Events are read from the SQS queue named like the
configuration set, in the same region and AWS account.

Sending. One ``SendEmail`` call per message, one recipient each, so the message keeps its
own one-click unsubscribe headers (``List-Unsubscribe`` then ``List-Unsubscribe-Post``,
RFC 8058, set as ``Content.Simple.Headers``; SES list management is not used: the product
keeps consent and suppression itself). Each message is sent through the account's
configuration set, tagged with its key, campaign and organization. SES takes no
idempotency key, so a message is sent once and its outcome recorded: an error after the
request may have reached SES (a timeout, a dropped connection, a server error) makes it
``unknown``, never sent again, and stops the batch (the rest ``unsent``); its events, which
carry its key, settle it. The client never retries a send (``total_max_attempts`` 1).
Before a batch the account's quota is read (``GetAccount``): no more messages go than the
24-hour quota has left, at no more than the maximum send rate.

Events (resource ``email_events``): delivery, bounce and complaint records become
``EmailEvent`` (a bounce SES calls ``Undetermined`` is kept as transient, so it does not
suppress the address); send, reject, open, click, delivery delay and the others are only
counted in the stored payload. Queue messages are deleted after the sync is stored
(``SyncResult.acknowledge``); a body that is not an SES record is left for the queue's
dead-letter queue. The connector reports no numbers yet: each event is read once, so day
counts must come from the recorded events (follow-up).
"""

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from email.utils import formataddr
from typing import TYPE_CHECKING, Any, Final, Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    EndpointConnectionError,
    NoCredentialsError,
)

from mos.connectors.amazon_ses import events as ses_events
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
    PermanentError,
    RateLimitedError,
    SendingDomain,
    SyncResult,
    SyncWindow,
    TransientError,
    Verification,
)

if TYPE_CHECKING:
    from mypy_boto3_sesv2 import SESV2Client
    from mypy_boto3_sqs import SQSClient

PLATFORM: Final = "amazon_ses"
EVENTS: Final = "email_events"
MAX_BATCH: Final = 50
ONE_CLICK: Final = "List-Unsubscribe=One-Click"
ORG_TAG: Final = ses_events.ORGANIZATION_TAG
# Queue reads per sync (ReceiveMessage gives at most 10 messages) and how long the messages
# read stay hidden from other reads while the sync is stored.
MAX_RECEIVES: Final = 200
VISIBILITY_SECONDS: Final = 900
# SES's advice when a quota is exceeded: wait up to 10 minutes, then try again.
QUOTA_WAIT: Final = 600.0
THROTTLE_WAIT: Final = 10.0
UNREACHABLE_WAIT: Final = 30.0

DOCS: Final = (
    "https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_SendEmail.html",
    "https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_ListManagementOptions.html",
    "https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_GetAccount.html",
    "https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_GetEmailIdentity.html",
    "https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_GetConfigurationSet.html",
    "https://docs.aws.amazon.com/ses/latest/dg/sending-email-list-management.html",
    "https://aws.amazon.com/blogs/messaging-and-targeting/using-one-click-unsubscribe-with-amazon-ses",
    "https://docs.aws.amazon.com/ses/latest/dg/event-destinations-manage.html",
    "https://docs.aws.amazon.com/ses/latest/dg/event-publishing-retrieving-sns-contents.html",
    "https://docs.aws.amazon.com/ses/latest/dg/event-publishing-retrieving-sns-examples.html",
    "https://docs.aws.amazon.com/sns/latest/dg/sns-large-payload-raw-message-delivery.html",
    "https://docs.aws.amazon.com/ses/latest/dg/manage-sending-quotas.html",
    "https://docs.aws.amazon.com/ses/latest/dg/manage-sending-quotas-errors.html",
    "https://docs.aws.amazon.com/ses/latest/dg/send-email-authentication-dkim-easy.html",
    "https://docs.aws.amazon.com/ses/latest/dg/mail-from.html",
    "https://docs.aws.amazon.com/ses/latest/dg/send-email-authentication-dmarc.html",
)

_REGION = re.compile(r"^[a-z]{2}(-[a-z]+)+-\d$")
_DOMAIN = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_CONFIGURATION_SET = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
# Codes that mean the call was refused before anything was sent.
_THROTTLED = {"TooManyRequestsException", "ThrottlingException", "Throttling"}
_DENIED = {
    "AccessDenied",
    "AccessDeniedException",
    "ExpiredToken",
    "ExpiredTokenException",
    "InvalidClientTokenId",
    "UnrecognizedClientException",
    "SignatureDoesNotMatch",
}
_ACCOUNT_WIDE = {
    "AccountSuspendedException",
    "SendingPausedException",
    "MailFromDomainNotVerifiedException",
    "NotFoundException",
}
_MESSAGE_REFUSED = {"MessageRejected", "BadRequestException"}


@dataclass(frozen=True)
class Ref:
    region: str
    domain: str
    configuration_set: str


def parse_ref(account_ref: str) -> Ref:
    """The account reference's parts, or ``PermanentError``."""
    parts = account_ref.split(":")
    if len(parts) != 3:
        raise PermanentError(
            "write the account ID as region:sending domain:configuration set, "
            "for example ap-south-1:mail.example.com:marketing"
        )
    region, domain, configuration_set = parts
    if not _REGION.match(region):
        raise PermanentError(f"{region!r} is not an AWS region")
    if not _DOMAIN.match(domain):
        raise PermanentError(f"{domain!r} is not a domain name in lower case")
    if not _CONFIGURATION_SET.match(configuration_set):
        raise PermanentError(f"{configuration_set!r} is not a configuration set name")
    return Ref(region, domain, configuration_set)


class Clients(Protocol):
    """AWS clients for one region, made with the process's own credentials."""

    def sesv2(self, region: str) -> "SESV2Client": ...

    def sqs(self, region: str) -> "SQSClient": ...


class AwsClients:
    """boto3 clients. SES calls are never retried by the client: a send retried after a
    timeout could send the message twice; a failed read is tried again by its workflow."""

    def __init__(self) -> None:
        self._made: dict[tuple[str, str], Any] = {}
        self._config = Config(connect_timeout=5, read_timeout=20, retries={"total_max_attempts": 1})

    def _client(self, service: str, region: str) -> Any:
        if (service, region) not in self._made:
            self._made[(service, region)] = boto3.client(
                service,  # type: ignore[call-overload]
                region_name=region,
                config=self._config,
            )
        return self._made[(service, region)]

    def sesv2(self, region: str) -> "SESV2Client":
        client: SESV2Client = self._client("sesv2", region)
        return client

    def sqs(self, region: str) -> "SQSClient":
        client: SQSClient = self._client("sqs", region)
        return client


# TXT records of a DNS name ([] when there are none).
TxtLookup = Callable[[str], Awaitable[list[str]]]


async def dns_txt(name: str) -> list[str]:
    import dns.asyncresolver
    import dns.exception
    import dns.resolver

    try:
        answer = await dns.asyncresolver.resolve(name, "TXT", lifetime=5.0)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return []
    except (dns.exception.Timeout, dns.resolver.NoNameservers) as exc:
        raise TransientError(f"DNS lookup of {name} failed: {type(exc).__name__}") from None
    return [b"".join(r.strings).decode("ascii", "replace") for r in answer]


def _code(exc: ClientError) -> str:
    return str(exc.response.get("Error", {}).get("Code", ""))


def _message(exc: ClientError) -> str:
    return str(exc.response.get("Error", {}).get("Message", ""))[:200]


def _status(exc: ClientError) -> int:
    return int(exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0))


def _tags(tags: object) -> dict[str, str]:
    if not isinstance(tags, list):
        return {}
    return {str(t["Key"]): str(t["Value"]) for t in tags if isinstance(t, dict) and "Key" in t}


class AmazonSES:
    def __init__(
        self,
        clients: Clients | None = None,
        txt: TxtLookup = dns_txt,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._clients = clients or AwsClients()
        self._txt = txt
        self._sleep = sleep
        self.profile = CapabilityProfile(
            platform=PLATFORM,
            version="1",
            channel="email",
            simulated=False,
            deployment_access=True,
            source_kind="email_provider",
            sync_resources=(EVENTS,),
            # Numbers per campaign come from the recorded events (follow-up), not from here.
            metrics=(),
            actions=("email.send", "email.test_send"),
            docs=DOCS,
            docs_reviewed_on=date(2026, 12, 17),
            # Calls per account; within a batch sending is paced by the account's own rate.
            rate_limit=BucketSpec(capacity=10, refill_per_second=1.0),
            sync_interval_hours=1,
            freshness_sla_hours=6,
            email=Email(
                name="Amazon SES", max_batch=MAX_BATCH, events=("delivery", "bounce", "complaint")
            ),
        )

    # --- reads ----------------------------------------------------------------------------

    def _live(self, account: Account) -> Ref:
        if account.realm != "live":
            raise PermanentError("Amazon SES serves only the live realm")
        return parse_ref(account.account_ref)

    async def _call[T](self, fn: Callable[..., T], **kwargs: Any) -> T:
        """One AWS call off the event loop, its errors as the connector contract's."""
        try:
            return await asyncio.to_thread(fn, **kwargs)
        except NoCredentialsError:
            raise AuthExpiredError("no AWS credentials in this deployment") from None
        except ClientError as exc:
            code = _code(exc)
            if code in _THROTTLED:
                raise RateLimitedError(THROTTLE_WAIT) from None
            if code in _DENIED:
                raise AuthExpiredError(f"AWS refused the credentials: {code}") from None
            if _status(exc) >= 500:
                raise TransientError(f"AWS error {code}") from None
            raise PermanentError(f"{code}: {_message(exc)}") from None
        except BotoCoreError as exc:
            raise TransientError(f"AWS unreachable: {type(exc).__name__}") from None

    async def _owned(self, account: Account, ref: Ref) -> dict[str, Any]:
        """The domain identity, once it and the configuration set are this organization's."""
        ses = self._clients.sesv2(ref.region)
        org = str(account.organization_id)
        identity = dict(await self._call(ses.get_email_identity, EmailIdentity=ref.domain))
        if identity.get("IdentityType") != "DOMAIN":
            raise PermanentError(f"{ref.domain} is not a domain identity in Amazon SES")
        if _tags(identity.get("Tags")).get(ORG_TAG) != org:
            raise PermanentError(f"{ref.domain} is not tagged {ORG_TAG}={org} in Amazon SES")
        config = await self._call(
            ses.get_configuration_set, ConfigurationSetName=ref.configuration_set
        )
        if _tags(config.get("Tags")).get(ORG_TAG) != org:
            raise PermanentError(
                f"configuration set {ref.configuration_set} is not tagged {ORG_TAG}={org}"
            )
        if config.get("SendingOptions", {}).get("SendingEnabled") is False:
            raise PermanentError(f"sending is turned off for {ref.configuration_set}")
        return identity

    async def verify_connection(self, account: Account) -> Health:
        try:
            ref = self._live(account)
            ses = self._clients.sesv2(ref.region)
            got = await self._call(ses.get_account)
            if not got.get("SendingEnabled"):
                return Health(False, f"sending is not enabled for the AWS account in {ref.region}")
            await self._owned(account, ref)
            sqs = self._clients.sqs(ref.region)
            await self._call(sqs.get_queue_url, QueueName=ref.configuration_set)
        except AuthExpiredError as exc:
            # Shown to the person connecting: the deployment's own setup, said plainly.
            if str(exc).startswith("no AWS credentials"):
                return Health(False, "email sending isn't set up for this app yet")
            return Health(False, str(exc)[:300])
        except (PermanentError, TransientError, RateLimitedError) as exc:
            return Health(False, str(exc)[:300])
        quota = got.get("SendQuota", {})
        where = "production" if got.get("ProductionAccessEnabled") else "the sandbox"
        return Health(
            True,
            f"Amazon SES in {ref.region}, {where}: {quota.get('Max24HourSend', 0):.0f} a day, "
            f"{quota.get('MaxSendRate', 0):.0f} a second; events from queue "
            f"{ref.configuration_set}",
        )

    async def _dmarc(self, domain: str) -> bool:
        """A DMARC record for the domain, or for a parent domain it falls under."""
        labels = domain.split(".")
        for start in range(len(labels) - 1):
            name = "_dmarc." + ".".join(labels[start:])
            records = await self._txt(name)
            if any(r.strip().upper().startswith("V=DMARC1") for r in records):
                return True
        return False

    async def domain(self, account: Account) -> SendingDomain:
        """DKIM as SES reads it (Easy DKIM signing, status SUCCESS); SPF as the custom MAIL
        FROM domain SES verified (so SPF aligns with the domain); DMARC from DNS, which SES
        does not report."""
        ref = self._live(account)
        identity = await self._owned(account, ref)
        verified = bool(identity.get("VerifiedForSendingStatus"))
        dkim_found = identity.get("DkimAttributes", {})
        dkim = (
            verified
            and dkim_found.get("Status") == "SUCCESS"
            and bool(dkim_found.get("SigningEnabled"))
        )
        mail_from = identity.get("MailFromAttributes", {})
        spf = mail_from.get("MailFromDomainStatus") == "SUCCESS"
        dmarc = await self._dmarc(ref.domain)
        missing = [
            what
            for what, ok in (
                ("SPF (a verified custom MAIL FROM domain)", spf),
                ("DKIM", dkim),
                ("DMARC", dmarc),
            )
            if not ok
        ]
        if not verified:
            detail = "the domain is not verified for sending in Amazon SES"
        elif missing:
            detail = f"{', '.join(missing)} not in place for the domain"
        else:
            detail = "SPF, DKIM, DMARC"
        return SendingDomain(ref.domain, spf, dkim, dmarc, detail)

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        """The events waiting in the account's queue (the window does not apply: each event
        is handed over once, and deleted once the sync is stored)."""
        ref = self._live(account)
        if resource != EVENTS:
            raise PermanentError(f"unknown resource {resource!r}")
        sqs = self._clients.sqs(ref.region)
        url = (await self._call(sqs.get_queue_url, QueueName=ref.configuration_set))["QueueUrl"]
        org = str(account.organization_id)
        kept: list[dict[str, object]] = []
        found: list[EmailEvent] = []
        handles: list[str] = []
        counts = {"other_accounts": 0, "unreadable": 0, "untagged": 0}
        seen: set[str] = set()
        for _ in range(MAX_RECEIVES):
            answer = await self._call(
                sqs.receive_message,
                QueueUrl=url,
                MaxNumberOfMessages=10,
                VisibilityTimeout=VISIBILITY_SECONDS,
                WaitTimeSeconds=0 if handles else 1,
            )
            messages = answer.get("Messages", [])
            if not messages:
                break
            for message in messages:
                try:
                    read = ses_events.read(ses_events.record_of(message.get("Body", "")))
                except ses_events.UnreadableError:
                    # Left in the queue: its redrive policy moves it to the dead-letter queue.
                    counts["unreadable"] += 1
                    continue
                handles.append(message["ReceiptHandle"])
                if read.organization != org or read.configuration_set != ref.configuration_set:
                    counts["other_accounts"] += 1
                    continue
                if not read.message_key:
                    counts["untagged"] += 1
                    continue
                if read.id in seen:
                    continue
                seen.add(read.id)
                kept.append(read.kept())
                if read.event is not None:
                    found.append(read.event)
        kept.sort(key=lambda e: (str(e["at"]), str(e["id"])))
        found.sort(key=lambda e: (e.occurred_at, e.provider_event_id))
        raw = json.dumps({"events": kept, **counts}, sort_keys=True, separators=(",", ":")).encode()

        async def acknowledge() -> None:
            for start in range(0, len(handles), 10):
                chunk = handles[start : start + 10]
                await self._call(
                    sqs.delete_message_batch,
                    QueueUrl=url,
                    Entries=[{"Id": str(n), "ReceiptHandle": h} for n, h in enumerate(chunk)],
                )

        return SyncResult(
            raw,
            "application/json",
            (),
            email_events=tuple(found),
            acknowledge=acknowledge if handles else None,
        )

    # --- sending --------------------------------------------------------------------------

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        raise PermanentError("email goes out in batches of messages, through send")

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        return Verification(result.status == "succeeded", "Amazon SES took the batch")

    def _check(self, ref: Ref, action: ApprovedAction, message: EmailMessage) -> None:
        approved = {action.payload.get("content_hash"), action.payload.get("content_hash_b")}
        if message.content_hash not in approved - {None}:
            raise PermanentError("a message's content is not what was approved")
        if message.from_address.rpartition("@")[2].lower() != ref.domain:
            raise PermanentError(f"messages are sent from {ref.domain} only")
        link = message.headers.get("List-Unsubscribe", "")
        if not (link.startswith("<https://") and link.endswith(">")):
            raise PermanentError("every message needs a List-Unsubscribe HTTPS link")
        if message.headers.get("List-Unsubscribe-Post") != ONE_CLICK:
            raise PermanentError("every message needs one-click unsubscribe (RFC 8058)")
        if ses_events.tag_value(message.key) is None:
            raise PermanentError("a message key SES cannot carry as a tag")
        if message.campaign_ref and ses_events.tag_value(message.campaign_ref) is None:
            raise PermanentError("a campaign reference SES cannot carry as a tag")
        if len(message.headers) > 15 or not all(
            k.isascii() and v.isascii() and v.isprintable() for k, v in message.headers.items()
        ):
            raise PermanentError("message headers must be at most 15, in printable ASCII")

    def _request(self, ref: Ref, account: Account, message: EmailMessage) -> dict[str, Any]:
        # List-Unsubscribe first, then List-Unsubscribe-Post, then any others.
        order = ["List-Unsubscribe", "List-Unsubscribe-Post"]
        names = order + sorted(k for k in message.headers if k not in order)
        tags = [
            {"Name": ses_events.KEY_TAG, "Value": ses_events.tag_value(message.key) or ""},
            {"Name": ORG_TAG, "Value": str(account.organization_id)},
        ]
        if message.campaign_ref:
            tags.append(
                {
                    "Name": ses_events.CAMPAIGN_TAG,
                    "Value": ses_events.tag_value(message.campaign_ref) or "",
                }
            )
        request: dict[str, Any] = {
            "FromEmailAddress": formataddr((message.from_name, message.from_address), "utf-8"),
            "Destination": {"ToAddresses": [message.to]},
            "Content": {
                "Simple": {
                    "Subject": {"Data": message.subject, "Charset": "UTF-8"},
                    "Body": {"Text": {"Data": message.text, "Charset": "UTF-8"}},
                    "Headers": [{"Name": n, "Value": message.headers[n]} for n in names],
                }
            },
            "EmailTags": tags,
            "ConfigurationSetName": ref.configuration_set,
        }
        if message.reply_to:
            request["ReplyToAddresses"] = [message.reply_to]
        return request

    async def send(
        self, account: Account, action: ApprovedAction, messages: tuple[EmailMessage, ...]
    ) -> tuple[MessageResult, ...]:
        ref = self._live(account)
        if action.action_type == "email.test_send":
            # One copy to the person who asked (not a batch of a campaign).
            if action.batch != 0 or len(messages) != 1:
                raise PermanentError("a test send is one message")
        elif action.action_type != "email.send" or action.batch < 1:
            raise PermanentError("only batches of an allowed email.send are sent")
        if not 0 < len(messages) <= MAX_BATCH:
            raise PermanentError(f"a batch has 1 to {MAX_BATCH} messages")
        for message in messages:
            self._check(ref, action, message)
        await self._owned(account, ref)
        ses = self._clients.sesv2(ref.region)
        quota = (await self._call(ses.get_account)).get("SendQuota", {})
        left = int(quota.get("Max24HourSend", 0) - quota.get("SentLast24Hours", 0))
        if left <= 0:
            raise RateLimitedError(QUOTA_WAIT)
        gap = 1.0 / max(float(quota.get("MaxSendRate", 1.0)), 1.0)
        results: list[MessageResult] = []
        for index, message in enumerate(messages):
            if index >= left:
                results.append(MessageResult(message.key, "unsent", None, "daily quota reached"))
                continue
            if index:
                await self._sleep(gap)
            outcome = await self._send_one(ses, ref, account, message, first=index == 0)
            results.append(outcome)
            if outcome.status in ("unknown", "unsent"):
                # Stop here: the rest go in a later batch.
                results.extend(
                    MessageResult(m.key, "unsent", None, "the batch stopped")
                    for m in messages[index + 1 :]
                )
                break
        return tuple(results)

    async def _send_one(
        self,
        ses: "SESV2Client",
        ref: Ref,
        account: Account,
        message: EmailMessage,
        *,
        first: bool,
    ) -> MessageResult:
        """One message. Refusals that hold for the whole account are raised for the first
        message (nothing was sent) and end the batch after it (the message ``unsent``)."""
        request = self._request(ref, account, message)
        try:
            answer = await asyncio.to_thread(ses.send_email, **request)
        except (EndpointConnectionError, ConnectTimeoutError):
            # The request never reached SES.
            if first:
                raise RateLimitedError(UNREACHABLE_WAIT) from None
            return MessageResult(message.key, "unsent", None, "Amazon SES unreachable")
        except NoCredentialsError:
            if first:
                raise AuthExpiredError("no AWS credentials in this deployment") from None
            return MessageResult(message.key, "unsent", None, "no AWS credentials")
        except ClientError as exc:
            code = _code(exc)
            if code in _THROTTLED or code == "LimitExceededException":
                wait = QUOTA_WAIT if "quota" in _message(exc).lower() else THROTTLE_WAIT
                if first:
                    raise RateLimitedError(wait) from None
                return MessageResult(message.key, "unsent", None, "Amazon SES asked to slow down")
            if code in _DENIED:
                if first:
                    raise AuthExpiredError(f"AWS refused the credentials: {code}") from None
                return MessageResult(message.key, "unsent", None, code)
            if code in _ACCOUNT_WIDE:
                if first:
                    raise PermanentError(f"{code}: {_message(exc)}") from None
                return MessageResult(message.key, "unsent", None, code)
            if code in _MESSAGE_REFUSED:
                return MessageResult(message.key, "failed", None, f"{code}: {_message(exc)}")
            # A server error: SES may have taken it.
            return MessageResult(message.key, "unknown", None, f"no answer ({code})")
        except BotoCoreError:
            # A timeout or a dropped connection after the request went: it may have gone.
            return MessageResult(message.key, "unknown", None, "no answer")
        ref_id = answer.get("MessageId")
        if not ref_id:
            return MessageResult(message.key, "unknown", None, "no message id in the answer")
        return MessageResult(message.key, "sent", ref_id)
