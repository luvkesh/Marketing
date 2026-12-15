"""Sending a broadcast's batch of template messages (backlog 6.6.2): Meta's rates and
messaging limits read in whole numbers, the simulated Cloud API sends one message at a
time as Meta does, and the connector worker sends each batch once, as its own execution,
with no phone number in what it records."""

import json
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from mos.budget import ledger
from mos.budget import service as budgets
from mos.connectors import registry
from mos.connectors.sdk import AuthExpiredError, PermanentError, TemplateMessage
from mos.connectors.simulated.whatsapp import SimulatedWhatsApp
from mos.connectors.whatsapp_cloud import parse, rates
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import S3ObjectStore
from mos.governance import execution
from mos.governance import service as gateway
from mos.governance.models import ActionRequest
from mos.integrations import service as integrations
from mos.integrations import worker
from tests.conftest import DbHandles
from tests.connector_conformance import approved, check_whatsapp_sending, demo_account
from tests.helpers import make_client
from tests.test_ad_launch import person
from tests.test_calendar import Team, team
from tests.test_publications import connect
from tests.test_publish_engine import TOKENS

ASHA = "919800000101"  # wrote to every twin number an hour before it was first used


def twin() -> SimulatedWhatsApp:
    found = registry.connectors()["simulated_whatsapp"]
    assert isinstance(found, SimulatedWhatsApp)
    return found


def batch(n: int = 1, name: str = "hello_world", language: str = "en_US") -> Any:
    return replace(
        approved("whatsapp.broadcast", f"broadcast-{uuid4()}", template_name=name,
                 language=language),
        batch=n,
    )  # fmt: skip


def to(*numbers: str, name: str = "hello_world") -> tuple[TemplateMessage, ...]:
    return tuple(TemplateMessage(f"m:{n}", n, name, "en_US") for n in numbers)


def test_india_s_rates_are_whole_paise_per_thousand_and_dearer_past_the_confirmed_quarter() -> None:
    day = rates.CONFIRMED_UNTIL
    assert rates.per_thousand("INR", "919800000101", "MARKETING", day) == 86_310
    assert rates.per_thousand("INR", "+919800000101", "UTILITY", day) == 11_500
    # The next quarter's rate is not known: half as much again, rounded up.
    later = day + timedelta(days=1)
    assert rates.per_thousand("INR", "919800000101", "MARKETING", later) == 129_465
    # 100 marketing messages are ₹86.31; one is a whole paisa at most, rounded up.
    numbers = [f"9198000{n:05d}" for n in range(100)]
    assert rates.most("INR", numbers, "MARKETING", day, day) == 8_631
    assert rates.most("INR", numbers[:1], "UTILITY", day, day) == 12
    assert rates.most("INR", numbers, "MARKETING", day, later) == 12_947
    # No rate, no price: another country, another currency, an unknown category.
    assert rates.per_thousand("INR", "14155550100", "MARKETING", day) is None
    assert rates.per_thousand("USD", "919800000101", "MARKETING", day) is None
    assert rates.per_thousand("INR", "919800000101", "AUTHENTICATION", day) is None
    assert rates.most("INR", [*numbers, "14155550100"], "MARKETING", day, day) is None


@pytest.mark.parametrize(
    ("platform", "limit"),
    [
        ("TIER_50", 50),
        ("TIER_250", 250),
        ("TIER_2K", 2_000),
        ("TIER_10K", 10_000),
        ("tier_100k", 100_000),
        ("TIER_UNLIMITED", None),
        ("UNTIERED", 50),
        ("", 50),
        ("TIER_0", 50),
    ],
)
def test_a_messaging_limit_reads_as_customers_and_an_unknown_one_as_the_lowest(
    platform: str, limit: int | None
) -> None:
    assert parse.messaging_limit(platform) == limit


def test_the_business_and_the_send_answer_read_as_meta_writes_them() -> None:
    raw = json.dumps(
        {"name": "Acme", "currency": "inr", "whatsapp_business_manager_messaging_limit": "TIER_2K"}
    )
    read = parse.business(raw.encode())
    assert (read.currency, read.messaging_limit, read.platform_limit) == ("INR", 2_000, "TIER_2K")
    with pytest.raises(PermanentError):
        parse.business(b'{"currency": "rupees"}')
    message = parse.template_message("919800000101", "hello_world", "en_US", "key-1")
    assert message["template"] == {"name": "hello_world", "language": {"code": "en_US"}}
    assert message["biz_opaque_callback_data"] == "key-1"
    with pytest.raises(PermanentError):
        parse.template_message("919800000101", "hello_world", "en_US", "k" * 513)
    assert parse.sent_id(b'{"messages": [{"id": "wamid.X"}]}') == "wamid.X"


async def test_the_twin_passes_the_conformance_kit_for_sending() -> None:
    await check_whatsapp_sending(twin(), demo_account(f"wa-{uuid4()}"))


async def test_the_twin_sends_only_approved_templates_to_numbers_on_whatsapp() -> None:
    account = demo_account(f"wa-{uuid4()}")
    connector = twin()
    business = await connector.business(account)
    assert (business.currency, business.messaging_limit) == ("INR", 250)
    results = await connector.send_templates(
        account, batch(), to("919800000201", "919800010000", "98000")
    )
    assert [r.status for r in results] == ["sent", "failed", "failed"]
    assert results[1].error is not None
    assert "131026" in results[1].error
    assert results[2].error is not None
    assert "131009" in results[2].error
    sent = connector.sent(account.account_ref)
    assert [(m.to, m.template, m.key) for m in sent] == [
        ("919800000201", "hello_world", "m:919800000201")
    ]

    # A template not in the account, or not of this language, is not sent.
    missing = await connector.send_templates(
        account, batch(name="spring_sale"), to("919800000202", name="spring_sale")
    )
    assert missing[0].error is not None
    assert "132001" in missing[0].error
    # Another template than the broadcast decided on refuses the whole batch.
    with pytest.raises(PermanentError):
        await connector.send_templates(account, batch(), to("919800000203", name="spring_sale"))
    assert len(connector.sent(account.account_ref)) == 1


async def test_the_twin_holds_a_business_to_its_messaging_limit_outside_service_windows() -> None:
    account = demo_account(f"wa-{uuid4()}")
    connector = twin()
    connector.set_business(account.account_ref, limit="TIER_50")
    numbers = [f"9198000{n:05d}" for n in range(1, 51)]
    first = await connector.send_templates(account, batch(1), to(*numbers))
    assert {r.status for r in first} == {"sent"}
    # The 51st customer outside a window is refused; one already messaged, and Asha, whose
    # window is open, are not new to the limit.
    more = await connector.send_templates(account, batch(2), to("919800099999", numbers[0], ASHA))
    assert [r.status for r in more] == ["failed", "sent", "sent"]
    assert more[0].error is not None
    assert "TIER_50" in more[0].error
    connector.set_business(account.account_ref, limit="TIER_UNLIMITED")
    later = await connector.send_templates(account, batch(3), to("919800099999"))
    assert later[0].status == "sent"


async def test_the_twin_loses_one_answer_and_sends_nothing_after_it() -> None:
    account = demo_account(f"wa-{uuid4()}:lost")
    connector = twin()
    results = await connector.send_templates(
        account, batch(), to("919800000301", "919800000302", "919800000303")
    )
    assert [r.status for r in results] == ["unknown", "unsent", "unsent"]
    assert [m.to for m in connector.sent(account.account_ref)] == ["919800000301"]
    with pytest.raises(AuthExpiredError):
        await connector.send_templates(
            demo_account(f"wa-{uuid4()}:auth_expired"), batch(), to("919800000304")
        )


# Through the Action Gateway and the connector worker.


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def spend(total_minor: int) -> dict[str, Any]:
    today = date.today().isoformat()
    return {
        "currency": "INR",
        "first_day": today,
        "last_day": today,
        "time_zone": "UTC",
        "total_minor": total_minor,
    }


async def decided(t: Team, test_db: DbHandles, key: str) -> ActionRequest:
    ctx = await person(t)
    async with tenant_session(ctx, test_db.app_maker) as session:
        await budgets.create(
            session,
            ctx,
            budgets.BudgetIn(
                name="WhatsApp",
                period="month",
                starts_on=date.today().replace(day=1),
                limit_minor=100_000,
                currency="INR",
                time_zone="Asia/Kolkata",
                brand_id=UUID(t.brand),
            ),
        )
        submitted = await gateway.submit(
            session,
            ctx,
            gateway.ActionRequestIn(
                brand_id=UUID(t.brand),
                action_type="whatsapp.broadcast",
                department="organic_social",
                channel="whatsapp",
                idempotency_key=key,
                payload={
                    "template_name": "hello_world",
                    "language": "en_US",
                    "recipients": 3,
                    "spend": spend(300),
                },
            ),
            gateway.user_requester(ctx),
            integrations=integrations.AccountIntegrations(),
        )
        return submitted.request


async def send(
    t: Team,
    test_db: DbHandles,
    store: S3ObjectStore,
    request: ActionRequest,
    n: int,
    account: dict[str, Any],
    *numbers: str,
) -> worker.BatchSent:
    ctx = await person(t)
    token = execution.issue(TOKENS.key, ctx, request, TOKENS.ttl_seconds, batch=n)
    messages = tuple(
        TemplateMessage(f"{request.id}:{uuid4()}", x, "hello_world", "en_US") for x in numbers
    )
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await worker.send_templates(
            session, ctx, store, TOKENS, token, account_id=UUID(account["id"]), messages=messages
        )


@pytest.mark.integration
async def test_a_batch_is_sent_once_as_its_own_execution_with_no_number_recorded(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    account = await connect(t, "simulated_whatsapp", f"wa-{t.org[:8]}")
    request = await decided(t, test_db, f"broadcast-{t.org}")
    assert request.decision == "allow", request.reasons
    done = await send(t, test_db, s3_store, request, 1, account, "919800000401", "919800010000")
    assert [r.status for r in done.results] == ["sent", "failed"]
    assert (done.execution.status, done.execution.verified) == ("succeeded", True)
    assert done.execution.verification_detail == (
        "the provider took 1 of 2 messages; delivery comes by events"
    )
    raw = (await s3_store.read(done.execution.raw_storage_key or "", 100_000)).decode()
    assert "9198000" not in raw
    # The broadcast's money is committed by its first batch, and stays committed.
    async with tenant_session(await person(t), test_db.app_maker) as session:
        held = await ledger.of_request(session, request.id)
    assert held
    assert {r.status for r in held} == {"committed"}

    with pytest.raises(ProblemError) as again:
        await send(t, test_db, s3_store, request, 1, account, "919800000402")
    assert again.value.code == "token_used"
    second = await send(t, test_db, s3_store, request, 2, account, "919800000402")
    assert second.execution.status == "succeeded"
    assert [m.to for m in twin().sent(account["account_ref"])] == ["919800000401", "919800000402"]


@pytest.mark.integration
async def test_a_lost_answer_leaves_its_message_unknown_and_the_rest_unsent(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    account = await connect(t, "simulated_whatsapp", f"wa-{t.org[:8]}:lost")
    request = await decided(t, test_db, f"broadcast-{t.org}")
    assert request.decision == "allow", request.reasons
    done = await send(t, test_db, s3_store, request, 1, account, "919800000501", "919800000502")
    assert [r.status for r in done.results] == ["unknown", "unsent"]
    assert done.execution.status == "unknown"
    # A failed batch of a broadcast never frees its money: earlier batches may have gone.
    async with tenant_session(await person(t), test_db.app_maker) as session:
        held = await ledger.of_request(session, request.id)
    assert {r.status for r in held} == {"committed"}


@pytest.mark.integration
async def test_only_a_whatsapp_account_sends_template_messages(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await connect(t, "simulated_whatsapp", f"wa-{t.org[:8]}")
    email = await connect(t, "simulated_email", f"news-{t.org[:8]}")
    request = await decided(t, test_db, f"broadcast-{t.org}")
    with pytest.raises(ProblemError) as refused:
        await send(t, test_db, s3_store, request, 1, email, "919800000601")
    assert refused.value.code == "integration_not_connected"
