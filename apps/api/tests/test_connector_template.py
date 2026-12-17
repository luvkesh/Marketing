"""The connector template (backlog 9.7.1) passes the conformance kit against its twin.

``mos connector-new <platform>`` copies this file to ``tests/test_<platform>.py`` with the
names changed; a new connector keeps these tests passing as it is built from the docs.
"""

from datetime import date, timedelta

import pytest
from pydantic import SecretStr

from mos.connectors.sdk import (
    Account,
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    SyncWindow,
    TransientError,
)
from mos.connectors.template import DAILY, MAX_WINDOW_DAYS, PLATFORM, TemplateConnector
from mos.connectors.template.twin import ACCESS_TOKEN, TemplateTwin
from tests.connector_conformance import (
    approved,
    check_execute,
    check_profile,
    check_sync,
    demo_account,
    recent_window,
)


def account(token: str | None = ACCESS_TOKEN) -> Account:
    base = demo_account("acct-1")
    return Account(
        organization_id=base.organization_id,
        brand_id=base.brand_id,
        account_ref=base.account_ref,
        realm=base.realm,
        access_token=SecretStr(token) if token else None,
    )


def connector(twin: TemplateTwin) -> TemplateConnector:
    return TemplateConnector(twin.client())


async def test_the_template_passes_the_conformance_kit() -> None:
    twin = TemplateTwin()
    c = connector(twin)
    assert c.profile.platform == PLATFORM
    check_profile(c)
    window = recent_window()
    result = await c.sync(account(), DAILY, window)
    check_sync(result, c, window)
    assert len(result.observations) == window.days
    await check_execute(c, account())
    assert (await c.verify_connection(account())).ok


async def test_a_day_not_processed_is_missing_and_a_day_left_out_has_no_number() -> None:
    start = date(2026, 11, 1)
    twin = TemplateTwin({start: 40, start + timedelta(days=1): None})
    window = SyncWindow(start, start + timedelta(days=2))
    result = await connector(twin).sync(account(), DAILY, window)
    by_day = {o.period_start: o for o in result.observations}
    assert by_day[start].value == 40
    assert by_day[start].value_status == "present"
    missing = by_day[start + timedelta(days=1)]
    assert missing.value is None
    assert missing.value_status == "missing"
    # Missing is not zero: the third day is not in the answer and gets no observation.
    assert start + timedelta(days=2) not in by_day
    # The platform's answer is kept as it came.
    assert b'"sessions": null' in result.raw


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (429, RateLimitedError),
        (503, TransientError),
        (400, PermanentError),
    ],
)
async def test_platform_errors_map_to_the_contract(status: int, error: type[Exception]) -> None:
    twin = TemplateTwin()
    twin.fail = status
    twin.retry_after = "12" if status == 429 else None
    with pytest.raises(error) as raised:
        await connector(twin).sync(account(), DAILY, recent_window())
    if isinstance(raised.value, RateLimitedError):
        assert raised.value.retry_after_seconds == 12
    assert not (await connector(twin).verify_connection(account())).ok


async def test_an_expired_or_absent_sign_in_is_an_auth_error() -> None:
    twin = TemplateTwin()
    with pytest.raises(AuthExpiredError):
        await connector(twin).sync(account("someone-elses-token"), DAILY, recent_window())
    with pytest.raises(AuthExpiredError):
        await connector(twin).sync(account(None), DAILY, recent_window())
    assert twin.calls == ["GET /v1/accounts/acct-1/daily"]


async def test_windows_and_resources_are_checked_before_any_call() -> None:
    twin = TemplateTwin()
    c = connector(twin)
    end = date(2026, 11, 30)
    with pytest.raises(PermanentError):
        await c.sync(account(), DAILY, SyncWindow(end - timedelta(days=MAX_WINDOW_DAYS), end))
    with pytest.raises(PermanentError):
        await c.sync(account(), "something_else", recent_window())
    assert twin.calls == []


async def test_it_refuses_every_action() -> None:
    c = connector(TemplateTwin())
    with pytest.raises(PermanentError):
        await c.execute(account(), approved("social.publish_post"))


async def test_a_count_that_is_not_a_count_is_refused() -> None:
    start = date(2026, 11, 1)
    twin = TemplateTwin({start: 1.5})  # type: ignore[dict-item]
    with pytest.raises(PermanentError):
        await connector(twin).sync(account(), DAILY, SyncWindow(start, start))
