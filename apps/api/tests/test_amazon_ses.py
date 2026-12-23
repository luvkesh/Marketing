"""The Amazon SES connector (backlog 6.5.5): SES v2 calls checked against botocore's own
service model (``Stubber`` refuses a parameter or an answer field SES does not have), the
event queue against a local fake SQS (moto server)."""

import json
import socket
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import boto3
import pytest
from botocore.exceptions import NoCredentialsError, ReadTimeoutError
from botocore.stub import Stubber
from moto.server import ThreadedMotoServer

from mos.connectors import registry
from mos.connectors.amazon_ses import AmazonSES, parse_ref
from mos.connectors.amazon_ses import events as ses_events
from mos.connectors.sdk import (
    Account,
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    SyncWindow,
)
from tests.connector_conformance import (
    approved_batch,
    check_email,
    check_profile,
    check_sync,
    email_message,
)

if TYPE_CHECKING:
    from mypy_boto3_sesv2 import SESV2Client
    from mypy_boto3_sqs import SQSClient

REGION = "ap-south-1"
DOMAIN = "mail.example.test"
CONFIG = "brand-marketing"
REF = f"{REGION}:{DOMAIN}:{CONFIG}"


class Clients:
    def __init__(self, ses: Any, sqs: "SQSClient") -> None:
        self.ses = ses
        self._sqs = sqs

    def sesv2(self, region: str) -> "SESV2Client":
        assert region == REGION
        client: SESV2Client = self.ses
        return client

    def sqs(self, region: str) -> "SQSClient":
        assert region == REGION
        return self._sqs


class Interrupted:
    """The stubbed SES client, whose sends listed in ``drop`` time out after the request."""

    def __init__(self, client: "SESV2Client", drop: set[int]) -> None:
        self._client = client
        self._drop = drop
        self._sends = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)

    def send_email(self, **kwargs: Any) -> Any:
        self._sends += 1
        if self._sends in self._drop:
            raise ReadTimeoutError(endpoint_url="https://email.ap-south-1.amazonaws.com")
        return self._client.send_email(**kwargs)


@pytest.fixture(scope="module")
def sqs_endpoint() -> Iterator[str]:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=port, verbose=False)
    server.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.stop()


@pytest.fixture
def sqs(sqs_endpoint: str) -> "SQSClient":
    client: SQSClient = boto3.client(
        "sqs",
        region_name=REGION,
        endpoint_url=sqs_endpoint,
        aws_access_key_id="test",
        aws_secret_access_key="test",  # noqa: S106 - local fake SQS
    )
    for url in client.list_queues().get("QueueUrls", []):
        client.delete_queue(QueueUrl=url)
    client.create_queue(QueueName=CONFIG)
    return client


@pytest.fixture
def ses() -> Iterator[tuple["SESV2Client", Stubber]]:
    client: SESV2Client = boto3.client(
        "sesv2",
        region_name=REGION,
        aws_access_key_id="test",
        aws_secret_access_key="test",  # noqa: S106 - stubbed, never sent
    )
    with Stubber(client) as stubber:
        yield client, stubber
        stubber.assert_no_pending_responses()


def account(org: UUID | None = None, realm: str = "live", ref: str = REF) -> Account:
    return Account(org or uuid4(), uuid4(), ref, realm)  # type: ignore[arg-type]


def dmarc(found: dict[str, list[str]]) -> Any:
    async def lookup(name: str) -> list[str]:
        return found.get(name, [])

    return lookup


DMARC = dmarc({f"_dmarc.{DOMAIN}": ["v=DMARC1; p=quarantine"]})


async def no_sleep(_: float) -> None:
    return None


def connector(ses: Any, sqs: "SQSClient", txt: Any = DMARC) -> AmazonSES:
    return AmazonSES(Clients(ses, sqs), txt=txt, sleep=no_sleep)


def identity(org: UUID, **changes: Any) -> dict[str, Any]:
    found: dict[str, Any] = {
        "IdentityType": "DOMAIN",
        "VerifiedForSendingStatus": True,
        "VerificationStatus": "SUCCESS",
        "DkimAttributes": {"SigningEnabled": True, "Status": "SUCCESS"},
        "MailFromAttributes": {
            "MailFromDomain": f"bounce.{DOMAIN}",
            "MailFromDomainStatus": "SUCCESS",
            "BehaviorOnMxFailure": "USE_DEFAULT_VALUE",
        },
        "Tags": [{"Key": "mos-organization", "Value": str(org)}],
    }
    found.update(changes)
    return found


def owned(stubber: Stubber, org: UUID, config: bool = True, **changes: Any) -> None:
    stubber.add_response("get_email_identity", identity(org, **changes), {"EmailIdentity": DOMAIN})
    if not config:
        return
    stubber.add_response(
        "get_configuration_set",
        {
            "ConfigurationSetName": CONFIG,
            "SendingOptions": {"SendingEnabled": True},
            "Tags": [{"Key": "mos-organization", "Value": str(org)}],
        },
        {"ConfigurationSetName": CONFIG},
    )


def quota(stubber: Stubber, sent: float = 0, cap: float = 200, rate: float = 1) -> None:
    stubber.add_response(
        "get_account",
        {
            "SendingEnabled": True,
            "ProductionAccessEnabled": False,
            "SendQuota": {"Max24HourSend": cap, "MaxSendRate": rate, "SentLast24Hours": sent},
        },
        {},
    )


def sent(stubber: Stubber, n: int, params: Any = None) -> None:
    for i in range(n):
        stubber.add_response("send_email", {"MessageId": f"0109-ses-{i}-{uuid4()}"}, params)


def batch(n: int, domain: str = DOMAIN) -> tuple[Any, ...]:
    return tuple(
        email_message(f"email-campaign:{uuid4()}:{uuid4()}", f"r{i}@example.test", domain)
        for i in range(n)
    )


ACTION = approved_batch("campaign-1", 1, content_hash="c" * 64)


def test_profile_and_registry() -> None:
    ses = AmazonSES(txt=DMARC)
    check_profile(ses)
    assert ses.profile.email is not None
    assert ses.profile.email.max_batch == 50
    assert ses.profile.oauth_provider is None
    assert registry.get("amazon_ses").profile.platform == "amazon_ses"


def test_account_ref() -> None:
    assert parse_ref(REF).configuration_set == CONFIG
    for bad in ("mail.example.test", "mumbai:mail.example.test:x", f"{REGION}:Mail.X:c"):
        with pytest.raises(PermanentError):
            parse_ref(bad)


async def test_verify_connection(ses: tuple[Any, Stubber], sqs: "SQSClient") -> None:
    client, stubber = ses
    acct = account()
    quota(stubber)
    owned(stubber, acct.organization_id)
    health = await connector(client, sqs).verify_connection(acct)
    assert health.ok, health.detail
    assert "sandbox" in health.detail
    assert "200 a day" in health.detail


async def test_another_organizations_domain_is_refused(
    ses: tuple[Any, Stubber], sqs: "SQSClient"
) -> None:
    client, stubber = ses
    acct = account()
    quota(stubber)
    owned(stubber, uuid4(), config=False)
    health = await connector(client, sqs).verify_connection(acct)
    assert not health.ok
    assert "not tagged mos-organization" in health.detail
    # The demo realm is never served; nothing is called.
    demo = await connector(client, sqs).verify_connection(account(realm="demo"))
    assert not demo.ok


class NoCredentials:
    """An SES client in a deployment with no AWS credentials."""

    def get_account(self, **_: Any) -> Any:
        raise NoCredentialsError


async def test_no_credentials_is_said_plainly(sqs: "SQSClient") -> None:
    # The person connecting sees this sentence, not the operator's wording.
    health = await connector(NoCredentials(), sqs).verify_connection(account())
    assert not health.ok
    assert health.detail == "email sending isn't set up for this app yet"


async def test_missing_queue_is_refused(ses: tuple[Any, Stubber], sqs: "SQSClient") -> None:
    client, stubber = ses
    sqs.delete_queue(QueueUrl=sqs.get_queue_url(QueueName=CONFIG)["QueueUrl"])
    acct = account()
    quota(stubber)
    owned(stubber, acct.organization_id)
    health = await connector(client, sqs).verify_connection(acct)
    assert not health.ok


async def test_domain_records(ses: tuple[Any, Stubber], sqs: "SQSClient") -> None:
    client, stubber = ses
    acct = account()
    owned(stubber, acct.organization_id)
    ready = await connector(client, sqs).domain(acct)
    assert ready.ready, ready.detail
    # No custom MAIL FROM domain: SPF does not align with the domain.
    owned(
        stubber,
        acct.organization_id,
        MailFromAttributes={
            "MailFromDomain": f"bounce.{DOMAIN}",
            "MailFromDomainStatus": "PENDING",
            "BehaviorOnMxFailure": "USE_DEFAULT_VALUE",
        },
    )
    no_spf = await connector(client, sqs).domain(acct)
    assert (no_spf.spf, no_spf.dkim, no_spf.dmarc) == (False, True, True)
    assert "SPF" in no_spf.detail
    # DKIM pending, and DMARC only on the parent domain (it still applies).
    owned(
        stubber, acct.organization_id, DkimAttributes={"SigningEnabled": True, "Status": "PENDING"}
    )
    parent = dmarc({"_dmarc.example.test": ["v=DMARC1; p=none"]})
    found = await connector(client, sqs, parent).domain(acct)
    assert (found.spf, found.dkim, found.dmarc) == (True, False, True)
    owned(stubber, acct.organization_id)
    none = await connector(client, sqs, dmarc({})).domain(acct)
    assert not none.dmarc
    assert not none.ready


async def test_conformance(ses: tuple[Any, Stubber], sqs: "SQSClient") -> None:
    client, stubber = ses
    acct = account()
    owned(stubber, acct.organization_id)  # domain()
    owned(stubber, acct.organization_id)  # the good batch
    quota(stubber)
    sent(stubber, 2)
    await check_email(connector(client, sqs), acct)


async def test_one_message_per_recipient_with_its_headers_and_tags(
    ses: tuple[Any, Stubber], sqs: "SQSClient"
) -> None:
    client, stubber = ses
    acct = account()
    owned(stubber, acct.organization_id)
    quota(stubber)
    message = email_message(
        "email-campaign:11111111-1111-1111-1111-111111111111:22222222-2222-2222-2222-222222222222",
        "reader@example.test",
        DOMAIN,
        from_name="Bharat Travels",
        reply_to=f"help@{DOMAIN}",
        campaign_ref="11111111-1111-1111-1111-111111111111",
    )
    stubber.add_response(
        "send_email",
        {"MessageId": "0109-one"},
        {
            "FromEmailAddress": f"Bharat Travels <news@{DOMAIN}>",
            "Destination": {"ToAddresses": ["reader@example.test"]},
            "ReplyToAddresses": [f"help@{DOMAIN}"],
            "Content": {
                "Simple": {
                    "Subject": {"Data": "Monsoon fares", "Charset": "UTF-8"},
                    "Body": {"Text": {"Data": "Fares to Goa from 2,999.", "Charset": "UTF-8"}},
                    "Headers": [
                        {"Name": "List-Unsubscribe", "Value": "<https://app.example.test/u/token>"},
                        {"Name": "List-Unsubscribe-Post", "Value": "List-Unsubscribe=One-Click"},
                    ],
                }
            },
            "EmailTags": [
                {
                    "Name": "mos-key",
                    "Value": "email-campaign_11111111-1111-1111-1111-111111111111_"
                    "22222222-2222-2222-2222-222222222222",
                },
                {"Name": "mos-organization", "Value": str(acct.organization_id)},
                {"Name": "mos-campaign", "Value": "11111111-1111-1111-1111-111111111111"},
            ],
            "ConfigurationSetName": CONFIG,
        },
    )
    [result] = await connector(client, sqs).send(acct, ACTION, (message,))
    assert (result.status, result.provider_ref) == ("sent", "0109-one")


async def test_refused_before_sending(ses: tuple[Any, Stubber], sqs: "SQSClient") -> None:
    client, _ = ses
    acct = account()
    ses_connector = connector(client, sqs)
    with pytest.raises(PermanentError):
        await ses_connector.send(account(realm="demo"), ACTION, batch(1))
    plain_http = email_message(
        "k:1", "a@example.test", DOMAIN, headers={"List-Unsubscribe": "<http://localhost:3000/u>"}
    )
    underscore = email_message("bad_key", "a@example.test", DOMAIN)
    for message in (plain_http, underscore):
        with pytest.raises(PermanentError):
            await ses_connector.send(acct, ACTION, (message,))


async def test_quota_limits_the_batch(ses: tuple[Any, Stubber], sqs: "SQSClient") -> None:
    client, stubber = ses
    acct = account()
    owned(stubber, acct.organization_id)
    quota(stubber, sent=199)
    sent(stubber, 1)
    results = await connector(client, sqs).send(acct, ACTION, batch(3))
    assert [r.status for r in results] == ["sent", "unsent", "unsent"]
    owned(stubber, acct.organization_id)
    quota(stubber, sent=200)
    with pytest.raises(RateLimitedError):
        await connector(client, sqs).send(acct, ACTION, batch(1))


async def test_throttling(ses: tuple[Any, Stubber], sqs: "SQSClient") -> None:
    client, stubber = ses
    acct = account()
    owned(stubber, acct.organization_id)
    quota(stubber)
    stubber.add_client_error(
        "send_email", "TooManyRequestsException", "Maximum sending rate exceeded.", 429
    )
    with pytest.raises(RateLimitedError):
        await connector(client, sqs).send(acct, ACTION, batch(2))
    owned(stubber, acct.organization_id)
    quota(stubber)
    sent(stubber, 1)
    stubber.add_client_error(
        "send_email", "TooManyRequestsException", "Daily message quota exceeded.", 429
    )
    results = await connector(client, sqs).send(acct, ACTION, batch(3))
    assert [r.status for r in results] == ["sent", "unsent", "unsent"]


async def test_lost_answer_is_unknown_and_never_retried(
    ses: tuple[Any, Stubber], sqs: "SQSClient"
) -> None:
    client, stubber = ses
    acct = account()
    owned(stubber, acct.organization_id)
    quota(stubber)
    sent(stubber, 1)
    interrupted = Interrupted(client, drop={2})
    results = await connector(interrupted, sqs).send(acct, ACTION, batch(3))
    assert [r.status for r in results] == ["sent", "unknown", "unsent"]
    # A server error: SES may have taken it too.
    owned(stubber, acct.organization_id)
    quota(stubber)
    stubber.add_client_error("send_email", "InternalFailure", "", 500)
    results = await connector(client, sqs).send(acct, ACTION, batch(2))
    assert [r.status for r in results] == ["unknown", "unsent"]


async def test_refusals(ses: tuple[Any, Stubber], sqs: "SQSClient") -> None:
    client, stubber = ses
    acct = account()
    owned(stubber, acct.organization_id)
    quota(stubber)
    stubber.add_client_error("send_email", "MessageRejected", "Email address is not verified.")
    sent(stubber, 1)
    results = await connector(client, sqs).send(acct, ACTION, batch(2))
    assert [r.status for r in results] == ["failed", "sent"]
    owned(stubber, acct.organization_id)
    quota(stubber)
    stubber.add_client_error("send_email", "SendingPausedException", "paused")
    with pytest.raises(PermanentError):
        await connector(client, sqs).send(acct, ACTION, batch(2))
    stubber.add_client_error("get_email_identity", "AccessDeniedException", "no", 403)
    with pytest.raises(AuthExpiredError):
        await connector(client, sqs).send(acct, ACTION, batch(1))


# --- events -----------------------------------------------------------------------------


def record(
    kind: str, org: UUID, key: str | None, at: str = "2026-12-16T10:00:00.000Z", **body: Any
) -> dict[str, Any]:
    tags: dict[str, list[str]] = {
        "ses:configuration-set": [CONFIG],
        "ses:from-domain": [DOMAIN],
        "mos-organization": [str(org)],
    }
    if key is not None:
        tags["mos-key"] = [key.replace(":", "_")]
        tags["mos-campaign"] = [key.split(":")[1]]
    return {
        "eventType": kind,
        "mail": {
            "timestamp": "2026-12-16T09:59:58.000Z",
            "messageId": f"0109-{kind}-{key}",
            "source": f"news@{DOMAIN}",
            "destination": ["reader@example.test"],
            "tags": tags,
        },
        **body,
    }


def envelope(rec: dict[str, Any]) -> str:
    return json.dumps(
        {
            "Type": "Notification",
            "MessageId": str(uuid4()),
            "TopicArn": f"arn:aws:sns:{REGION}:111122223333:ses-events",
            "Message": json.dumps(rec),
            "Timestamp": "2026-12-16T10:00:01.000Z",
        }
    )


def test_reading_records() -> None:
    org = uuid4()
    key = f"email-campaign:{uuid4()}:{uuid4()}"
    undetermined = ses_events.read(
        record(
            "Bounce",
            org,
            key,
            bounce={
                "bounceType": "Undetermined",
                "bounceSubType": "Undetermined",
                "bouncedRecipients": [{"emailAddress": "reader@example.test"}],
                "timestamp": "2026-12-16T10:00:02.000Z",
                "feedbackId": "f-1",
            },
        )
    )
    assert undetermined.event is not None
    assert undetermined.event.bounce_type == "transient"
    assert undetermined.event.message_key == key
    assert undetermined.event.occurred_at == datetime(2026, 12, 16, 10, 0, 2, tzinfo=UTC)
    opened = ses_events.read(record("Open", org, key, open={"timestamp": "2026-12-16T11:00:00Z"}))
    assert opened.event is None
    assert ses_events.tag_value("a:b-c") == "a_b-c"
    assert ses_events.tag_value("a_b") is None
    with pytest.raises(ses_events.UnreadableError):
        ses_events.record_of("not json")


async def test_sync_reads_the_queue_and_deletes_once_stored(
    ses: tuple[Any, Stubber], sqs: "SQSClient"
) -> None:
    client, _ = ses
    acct = account()
    org = acct.organization_id
    url = sqs.get_queue_url(QueueName=CONFIG)["QueueUrl"]
    key = f"email-campaign:{uuid4()}:{uuid4()}"
    bodies = [
        envelope(record("Send", org, key, send={})),
        envelope(
            record(
                "Delivery",
                org,
                key,
                delivery={
                    "timestamp": "2026-12-16T10:00:03.000Z",
                    "recipients": ["reader@example.test"],
                    "smtpResponse": "250 ok",
                },
            )
        ),
        # Raw message delivery: the record itself.
        json.dumps(
            record(
                "Bounce",
                org,
                key,
                bounce={
                    "bounceType": "Permanent",
                    "bounceSubType": "General",
                    "bouncedRecipients": [
                        {"emailAddress": "reader@example.test", "diagnosticCode": "550 user"}
                    ],
                    "timestamp": "2026-12-16T10:00:04.000Z",
                    "feedbackId": "f-2",
                },
            )
        ),
        envelope(
            record(
                "Complaint",
                org,
                key,
                complaint={
                    "complainedRecipients": [{"emailAddress": "reader@example.test"}],
                    "timestamp": "2026-12-16T10:05:00.000Z",
                    "feedbackId": "f-3",
                    "complaintFeedbackType": "abuse",
                },
            )
        ),
        # Another organization's event, and one with no key: read, never kept.
        envelope(record("Delivery", uuid4(), key, delivery={"timestamp": "2026-12-16T10:00Z"})),
        envelope(record("Delivery", org, None, delivery={"timestamp": "2026-12-16T10:00Z"})),
        "not an SES record",
    ]
    for body in bodies:
        sqs.send_message(QueueUrl=url, MessageBody=body)
    ses_connector = connector(client, sqs)
    window = SyncWindow(datetime(2026, 12, 16).date(), datetime(2026, 12, 16).date())
    result = await ses_connector.sync(acct, "email_events", window)
    check_sync(result, ses_connector, window)
    assert [(e.kind, e.bounce_type) for e in result.email_events] == [
        ("delivery", None),
        ("bounce", "permanent"),
        ("complaint", None),
    ]
    assert {e.message_key for e in result.email_events} == {key}
    assert all(
        e.provider_ref == f"0109-{k}-{key}"
        for e, k in zip(result.email_events, ("Delivery", "Bounce", "Complaint"), strict=True)
    )
    raw = json.loads(result.raw)
    assert [e["kind"] for e in raw["events"]] == ["Send", "Delivery", "Bounce", "Complaint"]
    assert (raw["other_accounts"], raw["untagged"], raw["unreadable"]) == (1, 1, 1)
    # Never an address in what is kept.
    assert "reader@" not in result.raw.decode()
    assert result.acknowledge is not None

    def waiting() -> tuple[int, int]:
        found = sqs.get_queue_attributes(
            QueueUrl=url,
            AttributeNames=["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"],
        )["Attributes"]
        return (
            int(found["ApproximateNumberOfMessages"]),
            int(found["ApproximateNumberOfMessagesNotVisible"]),
        )

    # Until stored, everything read stays in the queue (hidden from other reads).
    assert waiting() == (0, 7)
    await result.acknowledge()
    # Only the unreadable body stays, for the dead-letter queue.
    assert waiting() == (0, 1)
    again = await ses_connector.sync(acct, "email_events", window)
    assert again.email_events == ()
    assert again.acknowledge is None
    with pytest.raises(PermanentError):
        await ses_connector.sync(account(org, realm="demo"), "email_events", window)
