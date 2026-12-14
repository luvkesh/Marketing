"""The simulated email provider (backlog 6.5.5): domain records, per-recipient outcomes,
no idempotency, and the failures a real provider shows."""

import pytest

from mos.connectors.sdk import AuthExpiredError, PermanentError, RateLimitedError, TransientError
from mos.connectors.simulated.email import SimulatedEmail
from tests.connector_conformance import approved_batch, demo_account, email_message


async def test_the_domain_is_ready_only_with_spf_dkim_and_dmarc() -> None:
    twin = SimulatedEmail()
    ready = await twin.domain(demo_account("Aertrip News"))
    assert (ready.domain, ready.ready) == ("aertrip-news.mail.simulated.invalid", True)
    for missing in ("no_spf", "no_dkim", "no_dmarc"):
        domain = await twin.domain(demo_account(f"news:{missing}"))
        assert not domain.ready
        assert missing.removeprefix("no_").upper() in domain.detail


async def test_each_message_gets_its_outcome_and_resending_sends_again() -> None:
    twin = SimulatedEmail()
    account = demo_account("news")
    domain = twin.domain_of("news")
    action = approved_batch("c1", 1, content_hash="c" * 64)
    batch = (
        email_message("c1:a", "asha@example.test", domain),
        email_message("c1:b", "fail+ravi@example.test", domain),
        email_message("c1:c", "lost+meera@example.test", domain),
    )
    results = await twin.send(account, action, batch)
    assert [(r.key, r.status) for r in results] == [
        ("c1:a", "sent"),
        ("c1:b", "failed"),
        ("c1:c", "unknown"),
    ]
    assert results[1].error == "mailbox not found"
    # The lost message did go: the engine must never send it again.
    assert [s.key for s in twin.sent("news")] == ["c1:a", "c1:c"]
    again = await twin.send(account, action, batch[:1])
    assert again[0].provider_ref != results[0].provider_ref
    assert twin.times_sent("news", "c1:a") == 2


async def test_refusals_and_injected_failures() -> None:
    twin = SimulatedEmail()
    action = approved_batch("c1", 1, content_hash="c" * 64)
    with pytest.raises(AuthExpiredError):
        await twin.send(demo_account("news:auth_expired"), action, ())
    with pytest.raises(RateLimitedError):
        await twin.send(demo_account("news:rate_limited"), action, ())
    live = demo_account("news")
    live = type(live)(live.organization_id, live.brand_id, "news", "live")
    message = email_message("c1:a", "asha@example.test", twin.domain_of("news"))
    with pytest.raises(PermanentError, match="demo realm"):
        await twin.send(live, action, (message,))
    with pytest.raises(PermanentError, match="batches"):
        await twin.execute(demo_account("news"), action)
    transient = approved_batch("c1", 1, content_hash="c" * 64, simulate="transient")
    second = email_message("c1:b", "ravi@example.test", twin.domain_of("news"))
    with pytest.raises(TransientError):
        await twin.send(demo_account("news"), transient, (message, second))
    # The first message went before the connection dropped; the second did not.
    assert [s.key for s in twin.sent("news")] == ["c1:a"]
