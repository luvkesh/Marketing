"""One customer's comments and private messages, exported or erased at their request:
owners and admins only, erasing with a recent second step; the rows stay, empty, so a read
of the same messages again brings nothing back; replies to them that have not gone stop;
audit events carry counts only."""

import json
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.community import customer_data
from mos.community.models import CommunityComment, CommunityReply
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.leads import api as leads_api
from mos.model_gateway.models import ModelTranscript
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Message, ModelRequest
from tests.conftest import DbHandles
from tests.helpers import auth
from tests.test_calendar import Team
from tests.test_community_replies import body, send
from tests.test_first_hello_messages import client, one_chat, t
from tests.test_meta_messages import read_messages, system
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, Scripted
from tests.test_model_gateway import done as answer

pytestmark = pytest.mark.integration
__all__ = ["client", "t"]


async def erase(t: Team, comment_id: UUID, who: str = "owner", *, mfa: bool = True) -> object:
    return await t.client.post(
        f"{t.base}/comments/{comment_id}/customer/erase",
        json={"confirm": "erase"},
        headers=auth(t.subs[who], mfa=mfa),
    )


async def test_a_customer_s_messages_export_and_erase(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Lead Hunter's copy is erased first, while their platform id still names them (its own
    # tests cover what it erases).
    asked: list[tuple[str, str, int]] = []
    real = leads_api.erase_person

    async def erase_person(session: Any, ctx: OrgContext, brand_id: UUID, **kw: str) -> int:
        n = await session.scalar(
            select(CommunityComment.id)
            .where(CommunityComment.author_ref == kw["author_ref"])
            .limit(1)
        )
        asked.append((kw["channel"], kw["author_ref"], 0 if n is None else 1))
        return await real(session, ctx, brand_id, **kw)

    monkeypatch.setattr(leads_api, "erase_person", erase_person)
    first, newest = await one_chat(
        t, test_db, s3_store, "ig-erase-1", "My name is Priya, call me on my number", "Hello?"
    )
    # A teammate's reply that has gone, and one still queued.
    sent = await t.call("owner", "POST", f"/comments/{first.id}/replies", body("Hi Priya!"))
    assert sent.status_code == 201, sent.text
    assert await send(t, test_db, s3_store, sent.json()["id"]) == "sent"
    waiting = await t.call("marketer", "POST", f"/comments/{newest.id}/replies", body("Hello!"))
    assert waiting.status_code == 201, waiting.text

    # Only owners and admins see people's details.
    assert (await t.call("marketer", "GET", f"/comments/{newest.id}/customer")).status_code == 403
    out = (await t.call("owner", "GET", f"/comments/{newest.id}/customer")).json()
    texts = [w["text"] for w in out["written"]]
    assert texts[-2:] == ["My name is Priya, call me on my number", "Hello?"]
    assert [(r["text"], r["sent_by"]) for r in out["replies"]] == [
        ("Hi Priya!", "person"),
        ("Hello!", "person"),
    ]

    # The AI's records: one transcript names their message, one names someone else's.
    ctx = system(t)
    gateway = Gateway(
        {"anthropic": Scripted(answer("ok"), answer("ok")), "backup": Scripted()},
        ROUTES,
        BACKUP_PRICES,
    )
    async with tenant_session(ctx, test_db.app_maker) as session:
        for ref in (str(newest.id), "someone-else"):
            request = ModelRequest("default", "Triage", (Message("user", f'{{"ref": "{ref}"}}'),))
            await gateway.generate(session, ctx, request, brand_id=UUID(t.brand))

    # Erasing needs a recent second step, and is for owners and admins.
    assert (await erase(t, newest.id, mfa=False)).status_code == 401  # type: ignore[attr-defined]
    assert (await erase(t, newest.id, "marketer")).status_code == 403  # type: ignore[attr-defined]
    done = await erase(t, newest.id)
    assert done.status_code == 200, done.text  # type: ignore[attr-defined]
    counts = done.json()  # type: ignore[attr-defined]
    assert (counts["replies"], counts["stopped"]) == (2, 1)
    assert counts["messages"] == len(out["written"])
    assert counts["leads"] == 0  # no hunt ran, so no lead
    assert (counts["transcripts"], counts["runs"]) == (1, 0)
    assert asked == [("instagram_dm", newest.author_ref, 1)]

    async with tenant_session(system(t), test_db.app_maker) as s:
        rows = list(
            await s.scalars(
                select(CommunityComment).where(
                    CommunityComment.id.in_([UUID(w["id"]) for w in out["written"]])
                )
            )
        )
        assert {(r.text, r.author_name, r.status, r.note) for r in rows} == {
            ("", "", "dismissed", customer_data.ERASED)
        }
        replied = list(
            await s.scalars(
                select(CommunityReply)
                .where(CommunityReply.comment_id.in_([r.id for r in rows]))
                .order_by(CommunityReply.created_at)
            )
        )
        assert [(r.text, r.status) for r in replied] == [("", "sent"), ("", "failed")]
        assert replied[1].reason == customer_data.STOPPED
        events = list(
            await s.scalars(
                select(AuditEvent)
                .where(AuditEvent.action.like("community.customer.%"))
                .order_by(AuditEvent.seq)
            )
        )
        assert [e.action for e in events] == [
            "community.customer.exported",
            "community.customer.erased",
        ]
        # Counts only: never the customer's words or ids.
        assert all("Priya" not in str(e.data) for e in events)
        account_id = rows[0].integration_account_id
        kept = sorted(
            (await s.scalars(select(ModelTranscript.messages))).all(), key=lambda m: str(m)
        )
        assert kept == [[], [{"role": "user", "text": '{"ref": "someone-else"}'}]]
        proof_key = events[-1].data["proof_key"]
        assert proof_key.startswith(f"erasure-proofs/{t.org}/{t.brand}/")

    # A copy of everything erased is kept for a year, for owners only.
    copy = json.loads(await s3_store.read(proof_key, 1_000_000))
    assert [w["text"] for w in copy["customer"]["written"]][-1] == "Hello?"
    assert copy["lead_hunter"] == [
        {"channel": "instagram_dm", "author_ref": newest.author_ref, "leads": []}
    ]
    assert (await t.call("marketer", "GET", "/customer-erasures")).status_code == 403
    listed = (await t.call("owner", "GET", "/customer-erasures")).json()
    assert [(x["messages"], x["has_copy"]) for x in listed] == [(len(out["written"]), True)]
    link = f"{t.base}/customer-erasures/{listed[0]['id']}/copy"
    no_step = await t.client.post(link, headers=auth(t.subs["owner"], mfa=False))
    assert no_step.status_code == 401
    got = await t.client.post(link, headers=auth(t.subs["owner"], mfa=True))
    assert got.status_code == 200, got.text
    assert got.json()["url"].startswith("http")

    # Reading the same messages again brings nothing back, and a second erase is refused.
    await read_messages(t, test_db, s3_store, str(account_id), days=20)
    async with tenant_session(system(t), test_db.app_maker) as s:
        again = await s.get(CommunityComment, first.id)
        assert again is not None
        assert (again.text, again.author_name) == ("", "")
    assert (await erase(t, newest.id)).status_code == 409  # type: ignore[attr-defined]
