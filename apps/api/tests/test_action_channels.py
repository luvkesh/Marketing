"""``ActionType.channels`` (mos.governance.catalog) against the connectors: every connector
that carries out an action does it on a channel the catalogue names, so a channel's
autonomy setting never misses an action that really happens there."""

from mos.connectors.registry import connectors
from mos.governance.catalog import ACTION_TYPES


def test_every_connector_action_happens_on_a_channel_the_catalogue_names() -> None:
    wrong = sorted(
        f"{platform}: {action} on {connector.profile.channel}"
        for platform, connector in connectors().items()
        for action in connector.profile.actions
        if (channels := ACTION_TYPES[action].channels) is not None
        and connector.profile.channel not in channels
    )
    assert wrong == []


def test_actions_without_a_connector_carry_no_channel() -> None:
    # Planning a month and starting a test are asked with no channel at all.
    for key in ("calendar.plan_month", "experiment.start", "strategy.revise"):
        action = ACTION_TYPES[key]
        assert (action.needs_integration, action.channels) == (False, frozenset())


def test_the_approval_digests_come_on_their_own_channel() -> None:
    # notices/digest.py asks each with channel "email" or "whatsapp".
    assert ACTION_TYPES["email.approval_digest"].channels == frozenset({"email"})
    assert ACTION_TYPES["whatsapp.approval_digest"].channels == frozenset({"whatsapp"})
    # notices/daily_grow.py asks it with channel "email".
    assert ACTION_TYPES["email.daily_grow"].channels == frozenset({"email"})


def test_a_calendar_revision_carries_its_entrys_channel() -> None:
    # planning/proposals.py asks it with the entry's channel, any publishing channel.
    assert ACTION_TYPES["calendar.revise_future"].channels is None
