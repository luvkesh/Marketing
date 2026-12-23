"""Connecting an Amazon SES account (backlog 6.5.5): without a sign-in, checked by the
connector, live realm; its events leave the queue only once the sync is stored."""

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest
from botocore.stub import Stubber
from httpx import AsyncClient

from mos.connectors import registry
from mos.connectors.amazon_ses import AmazonSES
from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_amazon_ses import (  # noqa: F401 (fixtures)
    CONFIG,
    DMARC,
    REF,
    Clients,
    envelope,
    no_sleep,
    owned,
    quota,
    record,
    ses,
    sqs,
    sqs_endpoint,
)
from tests.test_api_governance import Org
from tests.test_api_integrations import decisions, make_org

if TYPE_CHECKING:
    from mypy_boto3_sqs import SQSClient

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
def amazon(
    ses: tuple[Any, Stubber],  # noqa: F811
    sqs: "SQSClient",  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Stubber, "SQSClient"]:
    client, stubber = ses
    connector = AmazonSES(Clients(client, sqs), txt=DMARC, sleep=no_sleep)
    monkeypatch.setitem(registry.connectors(), "amazon_ses", connector)
    return stubber, sqs


async def connect(client: AsyncClient, org: Org) -> Any:
    return await client.post(
        f"{org.base}/brands/{org.brand_id}/integrations",
        json={"platform": "amazon_ses", "account_ref": REF, "display_name": "Brand mail"},
        headers=auth(org.owner),
    )


async def test_listed_as_connectable_without_a_sign_in(client: AsyncClient) -> None:
    org = await make_org(client)
    r = await client.get(f"{org.base}/connectors", headers=auth(org.owner))
    (found,) = [c for c in r.json() if c["platform"] == "amazon_ses"]
    assert (found["simulated"], found["sign_in"], found["connectable"]) == (False, None, True)
    assert found["actions"] == ["email.send", "email.test_send"]


async def test_connect_checks_the_account_and_is_live(
    client: AsyncClient, amazon: tuple[Stubber, "SQSClient"]
) -> None:
    stubber, _ = amazon
    org = await make_org(client)
    quota(stubber)
    owned(stubber, org.org_id)
    r = await connect(client, org)
    assert r.status_code == 201, r.text
    account = r.json()
    assert (account["status"], account["data_realm"], account["channel"]) == (
        "connected",
        "live",
        "email",
    )
    (decision,) = await decisions(client, org)
    assert (decision["action_type"], decision["decision"]) == ("integration.connect", "allow")


async def test_another_organizations_domain_is_not_connected(
    client: AsyncClient, amazon: tuple[Stubber, "SQSClient"]
) -> None:
    stubber, _ = amazon
    org = await make_org(client)
    quota(stubber)
    owned(stubber, uuid4(), config=False)
    r = await connect(client, org)
    assert r.status_code == 422
    assert r.json()["code"] == "connection_failed"
    # The platform's reason travels in the detail, where the web shows it.
    assert r.json()["title"] == "the platform did not accept the connection"
    assert isinstance(r.json()["detail"], str)
    assert r.json()["detail"]
    accounts = await client.get(
        f"{org.base}/brands/{org.brand_id}/integrations", headers=auth(org.owner)
    )
    assert accounts.json() == []


async def test_events_leave_the_queue_once_the_sync_is_stored(
    client: AsyncClient, amazon: tuple[Stubber, "SQSClient"]
) -> None:
    stubber, queue = amazon
    org = await make_org(client)
    quota(stubber)
    owned(stubber, org.org_id)
    account = (await connect(client, org)).json()
    url = queue.get_queue_url(QueueName=CONFIG)["QueueUrl"]
    key = f"email-campaign:{uuid4()}:{uuid4()}"
    queue.send_message(
        QueueUrl=url,
        MessageBody=envelope(
            record(
                "Delivery", UUID(str(org.org_id)), key, delivery={"timestamp": "2026-12-16T10:00Z"}
            )
        ),
    )
    r = await client.post(
        f"{org.base}/brands/{org.brand_id}/integrations/{account['id']}/sync",
        json={"resource": "email_events", "window_start": "2026-12-16", "window_end": "2026-12-16"},
        headers=auth(org.owner),
    )
    assert r.status_code in (200, 201), r.text
    found = queue.get_queue_attributes(
        QueueUrl=url,
        AttributeNames=["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"],
    )["Attributes"]
    assert (
        found["ApproximateNumberOfMessages"],
        found["ApproximateNumberOfMessagesNotVisible"],
    ) == (
        "0",
        "0",
    )
