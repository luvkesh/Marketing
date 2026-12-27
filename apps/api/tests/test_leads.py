"""Lead scores (backlog EG.5): ``lead-score@1`` gives points for sign-ups, WhatsApp
messages and broadcast reads, halved every 30 days and capped per kind; a contact with
nothing counted has no score rather than zero; scores are people's details, kept from
viewers and other organizations."""

import random
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from mos.commerce.customers import contact_references
from mos.commerce.models import CustomerOrder
from mos.contacts.models import ConsentEvent, Contact
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.leads import scoring
from mos.leads import service as leads_service
from mos.leads.scoring import Fact
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_publications import connect
from tests.test_whatsapp_inbox import inbox_of, read

NOW = datetime(2027, 3, 1, 12, tzinfo=UTC)


def days_ago(n: float) -> datetime:
    return NOW - timedelta(days=n)


def test_points_halve_every_30_days_and_each_kind_is_capped() -> None:
    assert scoring.decay(20, days_ago(0), NOW) == Decimal("20.00")
    assert scoring.decay(20, days_ago(30), NOW) == Decimal("10.00")
    assert scoring.decay(20, days_ago(60), NOW) == Decimal("5.00")

    # Five WhatsApp messages today: only the newest three count (45), plus a form sign-up.
    facts = [Fact("whatsapp_message", days_ago(i / 10)) for i in range(5)]
    result = scoring.score([*facts, Fact("form_signup", days_ago(0))], NOW)
    assert [c.kind for c in result.counted].count("whatsapp_message") == 3
    assert result.value == 65
    assert result.band == "hot"
    assert result.last_activity == days_ago(0)

    # Never above 100.
    many = [
        Fact("double_opt_in", NOW),
        Fact("form_signup", NOW),
        *[Fact("whatsapp_message", NOW) for _ in range(3)],
        *[Fact("broadcast_read", NOW) for _ in range(4)],
    ]
    assert scoring.score(many, NOW).value == 100

    assert scoring.score([Fact("broadcast_read", days_ago(1))], NOW).band == "cool"
    assert scoring.score([Fact("double_opt_in", NOW)], NOW).band == "warm"


def test_no_activity_in_180_days_is_no_score_not_zero() -> None:
    old = scoring.score([Fact("double_opt_in", days_ago(181))], NOW)
    assert (old.value, old.band, old.counted) == (None, None, [])
    assert old.reason is not None
    assert scoring.score([], NOW).value is None


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def opt_in(method: str, when: datetime) -> dict[str, Any]:
    return {
        "channel": "email",
        "status": "opted_in",
        "method": method,
        "evidence": "Newsletter box on the checkout page",
        "notice_version": "privacy-2026-01",
        "occurred_at": when.isoformat(),
    }


@pytest.mark.integration
async def test_contacts_are_ranked_by_what_they_did(t: Team) -> None:
    now = datetime.now(UTC)
    meera = await t.made(
        "marketer",
        "POST",
        "/contacts",
        {"email": "meera@example.com", "name": "Meera", "consent": [opt_in("form", now)]},
    )
    old = await t.made(
        "marketer",
        "POST",
        "/contacts",
        {
            "email": "kabir@example.com",
            "name": "Kabir",
            "consent": [opt_in("double_opt_in", now - timedelta(days=30))],
        },
    )
    quiet = await t.made("marketer", "POST", "/contacts", {"email": "quiet@example.com"})

    # A WhatsApp question makes a contact and counts; the other customer's STOP does not.
    account = await connect(t, "simulated_whatsapp", f"waba-{uuid4().hex[:8]}")
    await read(t, account)
    messages = await inbox_of(t)
    asha_id = messages["Do you have fares to Shimla this weekend?"]["contact_id"]
    stopped_id = messages["STOP"]["contact_id"]

    assert problem(await t.call("viewer", "GET", "/leads")) == (403, "forbidden")
    r = await t.call("marketer", "GET", "/leads")
    assert r.status_code == 200, r.text
    leads = r.json()
    by_id = {lead["contact_id"]: lead for lead in leads}
    assert {meera["id"], asha_id, old["id"]} <= set(by_id)
    assert not {quiet["id"], stopped_id} & set(by_id)
    assert [lead["contact_id"] for lead in leads][:1] == [meera["id"]]  # 20 today
    assert by_id[meera["id"]]["score"]["value"] == "20"
    assert by_id[meera["id"]]["score"]["classification"] == "calculated"
    assert by_id[meera["id"]]["facts"][0]["label"] == "Signed up through a form"
    assert by_id[old["id"]]["score"]["value"] == "15"  # 30 points, 30 days ago
    assert by_id[asha_id]["facts"][0]["kind"] == "whatsapp_message"
    assert by_id[asha_id]["data_realm"] == "demo"

    none = await t.made("marketer", "GET", f"/leads/{quiet['id']}", None)
    assert none["score"]["status"] == "unavailable"
    assert none["score"]["value"] is None
    assert none["band"] is None
    assert "not tracked" in none["not_counted"]
    assert problem(await t.call("marketer", "GET", f"/leads/{uuid4()}")) == (404, "not_found")


def _random_facts(rng: random.Random, n: int) -> dict[UUID, list[Fact]]:
    kinds = list(scoring.POINTS)
    out: dict[UUID, list[Fact]] = {}
    for i in range(n):
        facts = [
            Fact(rng.choice(kinds), NOW - timedelta(seconds=rng.randrange(0, 200 * 86_400)))
            for _ in range(rng.randrange(0, 12))
        ]
        if i % 7 == 0:  # a busy contact: capped at 100
            facts += [Fact(k, NOW - timedelta(hours=rng.randrange(1, 48))) for k in kinds * 4]
        if i % 11 == 0:  # many with the very same facts: equal scores, ordered by id
            facts = [Fact("purchase", days_ago(10)), Fact("broadcast_read", days_ago(3))]
        out[UUID(int=rng.getrandbits(128))] = facts
    return out


def _exact_top(facts: dict[UUID, list[Fact]], n: int) -> list[tuple[UUID, int | None]]:
    scored = [(c, scoring.score(fs, NOW)) for c, fs in facts.items()]
    scored = [(c, s) for c, s in scored if s.value is not None]
    scored.sort(key=lambda x: (-(x[1].value or 0), str(x[0])))
    return [(c, s.value) for c, s in scored[:n]]


@pytest.mark.parametrize("seed", range(6))
def test_the_cheap_pre_rank_keeps_every_contact_the_exact_score_would_show(seed: int) -> None:
    """``ranked`` scores exactly only the contacts whose float score is near the n-th one;
    on many contacts with close, equal and capped scores the list is the same as scoring
    everyone exactly."""
    rng = random.Random(seed)  # noqa: S311 (test data, not a secret)
    facts = _random_facts(rng, 3_000)
    rough = {c: v for c, fs in facts.items() if (v := leads_service._rough(fs, NOW)) is not None}
    assert len(rough) == sum(1 for fs in facts.values() if scoring.score(fs, NOW).counted)
    everyone = _exact_top(facts, len(facts))
    # Small lists (inside the capped 100s) and lists whose last place falls among close
    # middle scores.
    for n in (1, 7, 50, 200, 500, 900, 1_300, 1_700, 5_000):
        short = leads_service._shortlist(rough, n)
        assert len(short) < len(rough) or n >= len(rough)
        assert _exact_top({c: facts[c] for c in short}, n) == everyone[:n]
    # The float sum is within the stated error of the exact (rounded) points.
    for c, value in rough.items():
        exact = sum((p.points for p in scoring.score(facts[c], NOW).counted), Decimal(0))
        assert abs(float(min(exact, Decimal(100))) - value) <= leads_service._ROUGH_ERROR


@pytest.mark.integration
async def test_ranked_leads_are_the_same_as_scoring_every_contact(
    t: Team, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Orders matched in one query over the window, contacts loaded only when shown: the
    same ids, scores and order as matching each contact's orders and scoring them all."""
    rng = random.Random(7)  # noqa: S311 (test data, not a secret)
    key = b"k" * 32
    now = datetime.now(UTC)
    org, brand = UUID(t.org), UUID(t.brand)
    ctx = OrgContext(org, "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        people: list[Contact] = []
        for i in range(160):
            realm = "demo" if i % 9 == 0 else "live"
            email = f"p{i}@example.com" if i % 5 else None
            phone = f"+9198{i:08d}" if i % 3 == 0 or email is None else None
            people.append(
                Contact(
                    organization_id=org,
                    brand_id=brand,
                    email=email,
                    email_hash=email and uuid4().hex * 2,
                    phone=phone,
                    phone_hash=phone and uuid4().hex * 2,
                    source="import",
                    data_realm=realm,
                )
            )
        session.add_all(people)
        await session.flush()
        n = 0
        for person in people:
            for _ in range(rng.randrange(0, 3)):
                at = now - timedelta(days=rng.uniform(0, 200))
                session.add(
                    ConsentEvent(
                        organization_id=org,
                        brand_id=brand,
                        contact_id=person.id,
                        channel="email",
                        purpose="marketing",
                        status="opted_in",
                        occurred_at=at,
                        recorded_at=at,
                        notice_version="privacy-2026-01",
                        method=rng.choice(("form", "double_opt_in", "import")),
                        evidence="Sign-up box",
                    )
                )
            for _ in range(rng.randrange(0, 5)):
                refs = contact_references(key, person.email, person.phone)
                value = rng.randrange(1, 50_000)
                # Some orders of the other realm (never matched), some refunded in full.
                realm = person.data_realm if rng.random() < 0.85 else "test"
                n += 1
                session.add(
                    CustomerOrder(
                        organization_id=org,
                        brand_id=brand,
                        source="demo" if realm == "demo" else "api",
                        external_id=f"o-{n}",
                        dedup_key=f"{n:064d}",
                        content_hash="0" * 64,
                        ordered_at=now - timedelta(days=rng.uniform(0, 200)),
                        currency="INR",
                        value_minor=value,
                        refunded_minor=value if rng.random() < 0.15 else rng.randrange(0, value),
                        customer_ref=rng.choice(refs),
                        data_realm=realm,
                    )
                )
        await session.flush()

        everyone = [p.id for p in people]
        facts = await leads_service._facts(
            session, brand, now - scoring.WINDOW, everyone, order_key=key
        )
        assert sum(f.kind == "purchase" for fs in facts.values() for f in fs) > 20
        expected = [
            (c, s.value)
            for c, s in sorted(
                (
                    (c, scoring.score(fs, now))
                    for c, fs in facts.items()
                    if scoring.score(fs, now).value is not None
                ),
                key=lambda x: (-(x[1].value or 0), str(x[0])),
            )
        ]
        assert len(expected) > 60
        for limit in (1, 10, 50, 500):
            got = await leads_service.ranked(session, brand, now, limit, order_key=key)
            assert [(lead.contact.id, lead.score.value) for lead in got] == expected[
                : min(limit, leads_service.MAX_LISTED)
            ]
            assert all(lead.channels is not None for lead in got)
        assert await leads_service.ranked(session, brand, now, 0, order_key=key) == []

        # A fact naming a contact that is not the brand's (a deleted one's message) is not
        # listed, and the next contact takes its place.
        real = leads_service._facts

        async def with_stranger(*args: Any, **kwargs: Any) -> dict[UUID, list[Fact]]:
            out = await real(*args, **kwargs)
            out[uuid4()] = [Fact("double_opt_in", now), Fact("form_signup", now)]
            return out

        monkeypatch.setattr(leads_service, "_facts", with_stranger)
        got = await leads_service.ranked(session, brand, now, 5, order_key=key)
        assert [(lead.contact.id, lead.score.value) for lead in got] == expected[:5]
