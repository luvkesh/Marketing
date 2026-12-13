"""Model transcripts (backlog 2.1.5): every attempt's request and answer are stored redacted,
PII fixtures never reach the table, and the table is append-only and tenant isolated."""

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.model_gateway import redaction, service
from mos.model_gateway.models import ModelTranscript
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Message, ModelRequest, Provider, ProviderUnavailableError
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, Scripted, done, ledger

# Secret-shaped fixtures are assembled at run time so the repository's secret scanner does
# not report them: they are AWS's documented example key and a JWT for a dummy subject.
JWT = ".".join(["eyJhbGciOiJIUzI1NiJ9", "eyJzdWIiOiIxMjM0NTY3ODkwIn0", "dozjgNryP4J3jVmNHl0w5N"])
# (text, redacted) pairs. Test numbers only: checksummed but not real people's.
PII = [
    ("Write to priya.sharma@example.co.in today", "Write to [EMAIL] today"),
    ("Call +91 98765 43210", "Call [PHONE]"),
    ("Call 09876543210 or 9876543210", "Call [PHONE] or [PHONE]"),
    ("UK office +44 20 7946 0958", "UK office [PHONE]"),
    ("US office +1 (415) 555-0132", "US office [PHONE]"),
    ("Pay priya@okaxis", "Pay [UPI]"),
    ("Card 4111 1111 1111 1111 exp 12/29", "Card [CARD] exp 12/29"),
    ("Card 5500-0000-0000-0004", "Card [CARD]"),
    ("Aadhaar 2341 2341 2346", "Aadhaar [AADHAAR]"),
    ("PAN ABCPE1234F", "PAN [PAN]"),
    ("from 203.0.113.42", "from [IP]"),
    ("key sk-ant-api03-abcdefghijklmnopqrstuvwx", "key [SECRET]"),
    ("AWS " + "AKIA" + "IOSFODNN7EXAMPLE", "AWS [SECRET]"),
    ("Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456", "Authorization: [SECRET]"),
    ("token " + JWT, "token [SECRET]"),
]
# Marketing text that must survive unchanged.
SAFE = [
    "Monsoon fares from ₹4,999 on 2026-07-01, 12% off, flight AI 101 and 6E 2134",
    "Budget 500000 paise, order 123456, version 1.2.3, CTR 0.042",
    "Follow @aertrip_fans and use #MonsoonSale",
    "Not a card 4111 1111 1111 1112, not Aadhaar 2341 2341 2345",
]


@pytest.mark.parametrize(("raw", "expected"), PII)
def test_pii_fixtures_are_redacted(raw: str, expected: str) -> None:
    assert redaction.redact(raw).text == expected


@pytest.mark.parametrize("raw", SAFE)
def test_marketing_text_is_kept(raw: str) -> None:
    assert redaction.redact(raw) == redaction.Redacted(raw, {})


def test_redactions_are_counted_by_kind() -> None:
    result = redaction.redact(" ".join(raw for raw, _ in PII[:3]))
    assert result.counts == {"email": 1, "phone": 3}


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


PII_REQUEST = ModelRequest(
    "default",
    "Customer: Priya, priya.sharma@example.co.in, +91 98765 43210.",
    (Message("user", "Draft a reply. Her card is 4111 1111 1111 1111."),),
)


async def generate(
    test_db: DbHandles, org: Org, primary: Scripted, backup: Scripted | None = None, **options: Any
) -> Any:
    providers: dict[str, Provider] = {"anthropic": primary, "backup": backup or Scripted()}
    gateway = Gateway(providers, ROUTES, BACKUP_PRICES, **options)
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await gateway.generate(session, ctx, PII_REQUEST, brand_id=org.brand_id)


async def transcripts(test_db: DbHandles, org: Org) -> list[ModelTranscript]:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        return list(await session.scalars(select(ModelTranscript).order_by(ModelTranscript.id)))


def stored(row: ModelTranscript) -> str:
    return json.dumps([row.system, row.messages, row.answer])


@pytest.mark.integration
async def test_every_attempt_is_stored_redacted(test_db: DbHandles, org: Org) -> None:
    answer = done("Hi Priya, we will call +91 98765 43210 today.")
    generation = await generate(
        test_db, org, Scripted(ProviderUnavailableError("overloaded")), Scripted(answer)
    )
    assert generation.status == "succeeded"
    failed_usage, served_usage = await ledger(test_db, org, generation.generation_id)
    failed, served = await transcripts(test_db, org)
    assert (failed.usage_id, served.usage_id) == (failed_usage.id, served_usage.id)
    assert failed.answer is None  # the outage had no answer
    assert served.system == "Customer: Priya, [EMAIL], [PHONE]."
    assert served.messages == [{"role": "user", "text": "Draft a reply. Her card is [CARD]."}]
    assert served.answer == "Hi Priya, we will call [PHONE] today."
    assert served.redactions == {"email": 1, "phone": 2, "card": 1}
    assert (served.redaction_version, served.structured, served.truncated) == (1, False, False)
    assert served.brand_id == org.brand_id
    for row in (failed, served):
        assert "example.co.in" not in stored(row)
        assert "98765" not in stored(row)
        assert "4111" not in stored(row)
    # Names are not detected (documented limitation).
    assert "Priya" in served.system


@pytest.mark.integration
async def test_transcripts_can_be_turned_off_and_are_capped(
    test_db: DbHandles, org: Org, monkeypatch: pytest.MonkeyPatch
) -> None:
    await generate(test_db, org, Scripted(done()), transcripts=False)
    assert await transcripts(test_db, org) == []
    monkeypatch.setattr(service, "TRANSCRIPT_MAX_CHARS", 20)
    await generate(test_db, org, Scripted(done("x" * 50)))
    (row,) = await transcripts(test_db, org)
    assert row.truncated
    assert row.answer == "x" * 20


@pytest.mark.integration
async def test_transcripts_are_append_only_and_isolated(
    test_db: DbHandles, client: AsyncClient, org: Org
) -> None:
    generation = await generate(test_db, org, Scripted(done()))
    other = await make_org(client)
    assert await transcripts(test_db, other) == []
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        with pytest.raises(DBAPIError, match="permission denied"):
            await session.execute(text("UPDATE model_transcript SET answer = 'x'"))
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        with pytest.raises(DBAPIError, match="permission denied"):
            await session.execute(text("DELETE FROM model_transcript"))
    # Another organization cannot attach a transcript to this organization's usage.
    (usage,) = await ledger(test_db, org, generation.generation_id)
    async with tenant_session(other.ctx(), test_db.app_maker) as session:
        session.add(
            ModelTranscript(
                id=uuid7(),
                organization_id=other.org_id,
                usage_id=usage.id,
                system="",
                messages=[],
                structured=False,
                redactions={},
                redaction_version=1,
                truncated=False,
            )
        )
        with pytest.raises(IntegrityError):
            await session.flush()
