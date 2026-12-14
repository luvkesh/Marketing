"""How each calendar placement is published (backlog 5.1.1, 5.1.2).

A placement (channel and format) is published by API when a connector for the channel
publishes the format by API, the account's sign-in granted the publishing scopes, and the
connector can run ``content.publish``; otherwise a person posts it (assisted mode), and the
reason says why. Everything here is computed from the connector profiles, so the answer can
never claim more than the code does.
"""

from collections.abc import Collection
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.connectors import registry
from mos.connectors.sdk import CapabilityProfile, PublishMode
from mos.integrations.models import IntegrationAccount
from mos.planning.calendar import CHANNEL_FORMATS
from mos.vault import service as vault

NAMES = {
    "instagram": "Instagram",
    "facebook": "Facebook",
    "youtube": "YouTube",
    "whatsapp": "WhatsApp",
    "linkedin": "LinkedIn",
    "x": "X",
    "email": "Email",
    "website": "the website",
}


@dataclass(frozen=True)
class Support:
    channel: str
    format: str
    # None when no connector serves the channel.
    platform: str | None
    simulated: bool
    mode: PublishMode
    reason: str


def _name(channel: str) -> str:
    return NAMES.get(channel, channel)


def mode_for(
    profile: CapabilityProfile, fmt: str, granted: Collection[str] | None = None
) -> tuple[PublishMode, str]:
    """How an account of this connector publishes a format. ``granted`` is the scopes its
    sign-in granted (None for simulated accounts, which have no sign-in)."""
    name = _name(profile.channel)
    publishing = profile.publishing
    if publishing is None or "content.publish" not in profile.actions:
        return "assisted", f"Publishing to {name} by API is not built yet; a person posts it."
    support = publishing.format(fmt)
    if support is None:
        return "assisted", f"{name} does not publish {fmt} by API; a person posts it."
    if support.mode != "api":
        return "assisted", support.reason
    if granted is not None:
        missing = [s for s in publishing.scopes if s not in granted]
        if missing:
            return "assisted", (
                f"The {name} sign-in did not allow {', '.join(missing)}. Sign in again and "
                "allow it to publish by API; until then a person posts it."
            )
    return "api", ""


def placements() -> list[Support]:
    """Every calendar placement with each connector that serves its channel, in calendar
    order. A channel no connector serves is listed once, as assisted."""
    profiles = [c.profile for c in registry.connectors().values()]
    out: list[Support] = []
    for channel, formats in CHANNEL_FORMATS.items():
        serving = [p for p in profiles if p.channel == channel]
        for fmt in formats:
            if not serving:
                out.append(
                    Support(
                        channel,
                        fmt,
                        None,
                        False,
                        "assisted",
                        f"No connector publishes to {_name(channel)} yet; a person posts it.",
                    )
                )
            for profile in serving:
                mode, reason = mode_for(profile, fmt)
                out.append(Support(channel, fmt, profile.platform, profile.simulated, mode, reason))
    return out


@dataclass(frozen=True)
class AccountFormat:
    format: str
    mode: PublishMode
    reason: str


@dataclass(frozen=True)
class AccountPublishing:
    account: IntegrationAccount
    formats: tuple[AccountFormat, ...]


async def account_modes(session: AsyncSession, brand_id: UUID) -> list[AccountPublishing]:
    """How each of the brand's accounts (not revoked) publishes each format of its channel
    (backlog 5.1.2)."""
    rows = await session.scalars(
        select(IntegrationAccount)
        .where(IntegrationAccount.brand_id == brand_id, IntegrationAccount.status != "revoked")
        .order_by(IntegrationAccount.connected_at, IntegrationAccount.id)
    )
    out: list[AccountPublishing] = []
    for row in rows:
        formats = CHANNEL_FORMATS.get(row.channel)
        if not formats:
            continue
        profile = registry.get(row.platform).profile
        granted: tuple[str, ...] | None = None
        if row.credential_id is not None:
            status = await vault.status(session, row.credential_id)
            granted = status.scopes if status is not None else ()
        elif not profile.simulated:
            granted = ()
        listed: list[AccountFormat] = []
        for fmt in formats:
            mode, reason = mode_for(profile, fmt, granted)
            if row.status != "connected":
                mode, reason = (
                    "assisted",
                    (
                        f"The account is {row.status}: reconnect it to publish by API; until "
                        "then a person posts it."
                    ),
                )
            listed.append(AccountFormat(fmt, mode, reason))
        out.append(AccountPublishing(row, tuple(listed)))
    return out
