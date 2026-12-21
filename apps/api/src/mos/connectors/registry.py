"""Connectors available to this deployment, by platform key."""

from functools import cache

from mos.connectors.amazon_ses import AmazonSES
from mos.connectors.bluesky import BlueskyConnector
from mos.connectors.discord import DiscordWebhookConnector
from mos.connectors.facebook_pages import FacebookPages
from mos.connectors.ga4 import GoogleAnalytics
from mos.connectors.google_ads.connector import GoogleAdsConnector
from mos.connectors.instagram import Instagram
from mos.connectors.line import LineConnector
from mos.connectors.mastodon import MastodonConnector
from mos.connectors.sdk import Connector, PermanentError
from mos.connectors.search_console import SearchConsole
from mos.connectors.simulated import SimulatedSocial
from mos.connectors.simulated.ads import SimulatedGoogleAds, SimulatedMetaAds
from mos.connectors.simulated.community_posting import SimulatedCommunityPoster
from mos.connectors.simulated.crm import twins as crm_twins
from mos.connectors.simulated.email import SimulatedEmail
from mos.connectors.simulated.pages import SimulatedAnalytics, SimulatedSearchConsole
from mos.connectors.simulated.publishing import TWINS, SimulatedPublisher
from mos.connectors.simulated.reviews import twins as review_twins
from mos.connectors.simulated.web_vitals import SimulatedWebVitals
from mos.connectors.simulated.website import CMS, SimulatedSite
from mos.connectors.simulated.whatsapp import SimulatedWhatsApp
from mos.connectors.telegram import TelegramConnector
from mos.connectors.viber import ViberConnector


@cache
def connectors() -> dict[str, Connector]:
    available: list[Connector] = [
        SimulatedSocial(),
        GoogleAnalytics(),
        SearchConsole(),
        FacebookPages(),
        Instagram(),
        AmazonSES(),
        MastodonConnector(),
        DiscordWebhookConnector(),
        BlueskyConnector(),
        TelegramConnector(),
        ViberConnector(),
        LineConnector(),
        GoogleAdsConnector(),
        *(SimulatedPublisher(channel) for channel in TWINS),
        *(SimulatedSite(cms) for cms in CMS),
        SimulatedEmail(),
        SimulatedWebVitals(),
        SimulatedSearchConsole(),
        SimulatedAnalytics(),
        SimulatedWhatsApp(),
        SimulatedMetaAds(),
        SimulatedGoogleAds(),
        *review_twins(),
        *crm_twins(),
        *(SimulatedCommunityPoster(channel) for channel in ("reddit", "discord")),
    ]
    return {c.profile.platform: c for c in available}


def get(platform: str) -> Connector:
    try:
        return connectors()[platform]
    except KeyError:
        raise PermanentError(f"no connector for {platform!r}") from None
