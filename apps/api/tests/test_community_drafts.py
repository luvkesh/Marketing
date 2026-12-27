"""Reply drafts for found threads (backlog 6.8.3): every save runs the QA checks; a draft
without the disclosure fails, and so do a near-copy of another reply of the brand's, a link
where links are not allowed, a figure from no claim and a claim that is not approved."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from mos.agents.contracts import ExternalReplyDraft, ExternalReplyRequest
from mos.agents.validation import CHECKS
from mos.core.disclosure import has_disclosure, links
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, team
from tests.test_community_sources import RULES

ANSWER = (
    "You can get a visa on arrival at Denpasar airport; keep your return ticket, a hotel "
    "booking and some cash ready, and check your passport has six months left."
)


def test_a_disclosure_names_the_brand_and_says_the_writer_is_with_it() -> None:
    assert has_disclosure("Happy to help. Disclosure: I work at Skyline Travel.", "Skyline Travel")
    assert has_disclosure("We at skyline  travel see this a lot!", "Skyline Travel")
    assert has_disclosure("I'm from Aertrip.com, for what it's worth.", "Aertrip.com")
    assert not has_disclosure("Skyline Travel is great. I work in tech.", "Skyline Travel")
    assert not has_disclosure("I work at a travel company.", "Skyline Travel")


def test_the_affiliation_must_be_with_the_brand() -> None:
    brand = "Jaipur Yatra"
    hidden = (
        "I work at TCS and once booked a Rajasthan trip with Jaipur Yatra. Go early.",
        "An employee of Jaipur Yatra told me the forts close at 5. Plan accordingly.",
        "The team at Jaipur Yatra was lovely to us.",
    )
    for text in hidden:
        assert not has_disclosure(text, brand), text
    open_ = (
        "I am the founder of Jaipur Yatra.",
        "Jaipur Yatra is my company.",
        "I'm an employee of Jaipur Yatra, for what it's worth.",
        "Our team at Jaipur Yatra sees this a lot.",
        "Disclosure: I\u2019m with Jaipur Yatra.",
        "I run Jaipur Yatra, so take this with salt.",
    )
    for text in open_:
        assert has_disclosure(text, brand), text
    assert links("see www.example.com or https://x.io/a and skyline.travel") == [
        "www.example.com",
        "https://x.io/a",
        "skyline.travel",
    ]
    assert links("e.g. 3.5 hours, i.e. not long") == []
    # t3-01: any top-level domain, e-mail addresses, full-width and written-out dots.
    assert links("pay at main-pay.xyz or pay.zz/abc, mail help@pay.co") == [
        "main-pay.xyz",
        "pay.zz/abc",
        "help@pay.co",
    ]
    assert links(
        "book on \uff4d\uff41\uff49\uff4e\uff0d\uff50\uff41\uff59\uff0e\uff43\uff4f\uff4d"
    ) == ["main-pay.com"]
    assert links("pay[.]com, pay (dot) in, pay dot shop, pay\u200b.com") == [
        "pay.com",
        "pay.in",
        "pay.shop",
        "pay.com",
    ]
    assert links("U.S. and U.K. trips at 10.30am, St.Petersburg, the A.I. team") == []


def test_the_writer_agent_output_is_checked_like_a_draft() -> None:
    check = CHECKS["community.external_reply@1"]
    given = ExternalReplyRequest(
        brand_name="Skyline Travel",
        language="en-IN",
        thread={"platform": "reddit", "title": "Bali visa?", "text": "Visa on arrival?"},
        links_allowed=False,
        reply_limit=200,
        claims=[{"ref": "k1", "text": "No convenience fee on domestic flights."}],
    )
    bad = ExternalReplyDraft(
        reply="Yes, and book at skyline.travel for 20% off!",
        claim_refs=["k9"],
        confidence="high",
        rationale="Answers it.",
    )
    codes = {i.code for i in check(bad, given, frozenset())}
    assert codes == {"no_disclosure", "link_not_allowed", "unsupported_figure", "unknown_claim"}
    good = ExternalReplyDraft(
        reply="Yes, on arrival. Disclosure: I work at Skyline Travel.",
        confidence="medium",
        rationale="Answers it and discloses.",
    )
    assert check(good, given, frozenset()) == []
    skipped = ExternalReplyDraft(confidence="low", rationale="Nothing to add here.")
    assert [i.code for i in check(skipped, given, frozenset())] == ["skip_without_reason"]


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def threads(t: Team, **rules: Any) -> tuple[str, list[dict[str, Any]]]:
    """The brand's name, and threads found in a demo subreddit with these rules."""
    body = {
        "name": f"r/travel-{uuid4().hex[:6]}",
        "platform": "reddit",
        "realm": "demo",
        "place": "travel",
        "terms": ["visa on arrival"],
        "rules": {**RULES, **rules},
    }
    source = await t.made("marketer", "POST", "/community-sources", body)
    await t.made("marketer", "POST", f"/community-sources/{source['id']}/discover", {"days": 14})
    found = (await t.call("viewer", "GET", f"/community-threads?source_id={source['id']}")).json()
    brands = (
        await t.client.get(f"/api/v1/orgs/{t.org}/brands", headers=auth(t.subs["owner"]))
    ).json()
    name = next(b["name"] for b in brands if b["id"] == t.brand)
    return name, found


def checks(draft: dict[str, Any]) -> list[str]:
    return [f["check"] for f in draft["qa"]["findings"]]


async def draft(t: Team, thread: dict[str, Any], text: str, **body: Any) -> dict[str, Any]:
    path = f"/community-threads/{thread['id']}/drafts"
    return await t.made("marketer", "POST", path, {"text": text, **body})


@pytest.mark.integration
async def test_a_draft_without_the_disclosure_fails_qa(t: Team) -> None:
    brand, (first, second, *_) = await threads(t)
    bare = await draft(t, first, ANSWER)
    assert (bare["qa_passed"], checks(bare)) == (False, ["disclosure_present@1"])
    assert bare["written_by"] == "person"
    assert "disclosure_present@1" in bare["qa"]["checks"]

    fixed = await t.made(
        "marketer",
        "PATCH",
        f"/community-drafts/{bare['id']}",
        {"text": f"{ANSWER} Disclosure: I work at {brand}."},
    )
    assert (fixed["qa_passed"], fixed["edited_by"] is not None) == (True, True)

    # The same words on another thread are a near-copy of the brand's reply.
    copy = await draft(t, second, f"{ANSWER}  Disclosure: I work at {brand}!")
    assert checks(copy) == ["not_near_identical@1"]

    discarded = await t.made(
        "marketer", "PATCH", f"/community-drafts/{copy['id']}", {"status": "discarded"}
    )
    assert discarded["status"] == "discarded"
    r = await t.call("marketer", "PATCH", f"/community-drafts/{copy['id']}", {"text": "x"})
    assert (r.status_code, r.json()["code"]) == (409, "draft_closed")
    # Other words for the other thread pass.
    other_words = "Most passports get it at the airport counter. Keep cash for the fee."
    again = await draft(t, second, f"{other_words} I work at {brand}.")
    assert again["qa_passed"] is True
    listed = (await t.call("viewer", "GET", f"/community-drafts?thread_id={second['id']}")).json()
    assert [d["id"] for d in listed] == [again["id"], copy["id"]]
    r = await t.call("viewer", "POST", f"/community-threads/{first['id']}/drafts", {"text": "x"})
    assert r.status_code == 403


@pytest.mark.integration
async def test_a_failed_draft_blocks_no_reply_like_it(t: Team) -> None:
    brand, (first, second, *_) = await threads(t)
    words = f"{ANSWER} I work at {brand}."
    failed = await draft(t, first, f"{words} See https://example.com")
    assert checks(failed) == ["no_link@1"]
    # The corrected words on another thread pass: the failed draft never goes out.
    fixed = await draft(t, second, words)
    assert fixed["qa_passed"] is True, fixed["qa"]


@pytest.mark.integration
async def test_links_figures_and_claims_are_checked(t: Team) -> None:
    brand, (thread, *_) = await threads(t)
    text = f"Try www.example.com, it is 30% cheaper. Disclosure: I work at {brand}."
    unknown = str(uuid4())
    made = await draft(t, thread, text, claim_ids=[unknown])
    assert checks(made) == ["claims_usable@1", "figures_from_claims@1", "no_link@1"]
    assert unknown in made["qa"]["findings"][0]["detail"]

    _, (open_thread, *_) = await threads(t, links_allowed=True)
    made = await draft(t, open_thread, f"See www.example.com. I work at {brand}.")
    assert made["qa_passed"] is True


@pytest.mark.integration
async def test_another_organization_sees_no_draft(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    brand, (thread, *_) = await threads(t)
    made = await draft(t, thread, f"{ANSWER} I work at {brand}.")
    other = await team(client, test_db)
    assert (await other.call("viewer", "GET", "/community-drafts")).json() == []
    r = await other.call("viewer", "GET", f"/community-drafts/{made['id']}")
    assert r.status_code == 404
    r = await other.call("marketer", "PATCH", f"/community-drafts/{made['id']}", {"text": "x"})
    assert r.status_code == 404
    r = await other.call(
        "marketer", "POST", f"/community-threads/{thread['id']}/drafts", {"text": "x"}
    )
    assert r.status_code == 404
    assert UUID(made["id"])
