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
    for key in ("calendar.plan_month", "experiment.start"):
        action = ACTION_TYPES[key]
        assert (action.needs_integration, action.channels) == (False, frozenset())
