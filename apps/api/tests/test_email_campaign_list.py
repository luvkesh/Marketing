"""The campaign list counts each campaign's recipients, as one campaign's page does (bug
sweep: the list showed a stray separator and no counts for queued campaigns)."""

from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from httpx import AsyncClient

from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_email_campaigns import ask, campaign, contact, email_adaptation
from tests.test_publications import connect


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def test_the_list_counts_recipients_by_status(t: Team, test_db: DbHandles) -> None:
    account = await connect(t, "simulated_email", f"news-{uuid4().hex[:8]}")
    for name in ("asha", "ravi"):
        await contact(t, f"{name}@example.test")
    draft = await campaign(t, await email_adaptation(t, test_db), account)
    queued = await campaign(t, await email_adaptation(t, test_db), account)
    assert (await ask(t, queued)).status_code == 202

    listed = {c["id"]: c for c in (await t.call("marketer", "GET", "/email-campaigns")).json()}
    assert listed[queued["id"]]["counts"]["pending"] == 2
    # A draft has no recipients yet: every status counts nothing.
    assert set(listed[draft["id"]]["counts"].values()) == {0}


async def test_senders_need_no_contacts_right(t: Team) -> None:
    """A writer without "See contacts" still picks the sender (v1-N04): the senders list is a
    brand read, like the connected accounts list; the contacts summary stays a contacts read."""
    account = await connect(t, "simulated_email", f"news-{uuid4().hex[:8]}")
    listed = await t.call("viewer", "GET", "/email-senders")
    assert listed.status_code == 200, listed.text
    assert account["id"] in [s["account_id"] for s in listed.json()]
    assert (await t.call("viewer", "GET", "/contacts/summary")).status_code == 403
