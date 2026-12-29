"""Action type catalogue (AUTONOMY_POLICY.md §3).

It is code, so every change is reviewed and covered by the gateway matrix tests. A new action
type must also be added to AUTONOMY_POLICY.md.
"""

from dataclasses import dataclass
from typing import Final

# Agent departments (AGENT_ARCHITECTURE.md §2). Autonomy is configured per department.
DEPARTMENTS: Final[tuple[str, ...]] = (
    "executive_strategy",
    "research",
    "content_strategy",
    "creative_production",
    "qa_governance",
    "organic_social",
    "website_seo",
    "paid_media",
    "community",
    "analytics",
    "experimentation",
    "governance",
)


@dataclass(frozen=True)
class ActionType:
    key: str
    # Departments whose agents (or people working for them) may request it.
    departments: frozenset[str]
    # What a person needs to request it directly.
    permission: str
    public_facing: bool = False
    financial: bool = False
    # Needs a budget reservation before it may run (gateway step 6).
    spends: bool = False
    # Needs a connected integration with valid credentials and scopes (step 2).
    needs_integration: bool = True
    # On the always-human list (AUTONOMY_POLICY.md §4): agents may never request it.
    always_human: bool = False
    # The autonomy level at which an agent's request may run without approval.
    allow_from_level: int = 4
    # Never "routine" (AUTONOMY_POLICY.md §3), so L4 still needs approval.
    never_routine: bool = False
    # Runs without a person only when routine, at L5 too (calendar.revise_future: nothing
    # within 48 hours changes without a person).
    routine_only: bool = False
    # One decision covers several executions, one per batch (email.send, whatsapp.broadcast:
    # one request per campaign with its recipient count, sent in batches). Each batch
    # redeems its own single-use token, and the pause and approval are checked again each
    # time; the sending module chooses each batch's recipients again at send time.
    batched: bool = False
    # A safety action only stops something (ads.pause, backlog 7.8.1): a pause or a
    # suspension never refuses it, and an active pause may ask for it itself (requester
    # type "pause") when it pauses the platform's campaigns under it, as may a hard budget
    # its spend reached (requester type "budget", 7.5.2).
    safety: bool = False
    # The channels its requests come on (the channel of the connector that carries it out, or
    # the requesting module's fixed channel); None: any channel. A setting for another
    # channel never applies to it (autonomy.matches), so a channel's preview leaves it out.
    # An empty set: its requests carry no channel. tests/test_action_channels.py checks this
    # against every connector.
    channels: frozenset[str] | None = None

    @property
    def sensitive(self) -> bool:
        """Public-facing and financial actions resolve autonomy to the lowest enclosing level."""
        return self.public_facing or self.financial


_OWNED = frozenset({"organic_social", "website_seo"})
_PUBLISH = "actions.execute"
_ADS = "ads.manage"
_EMAIL = frozenset({"email"})
_WHATSAPP = frozenset({"whatsapp"})
_WEBSITE = frozenset({"website"})
_LISTING = frozenset({"google_business"})

ACTION_TYPES: Final[dict[str, ActionType]] = {
    a.key: a
    for a in (
        ActionType("content.publish", _OWNED, _PUBLISH, public_facing=True),
        ActionType("content.edit_published", _OWNED, _PUBLISH, public_facing=True),
        ActionType("content.delete", _OWNED, _PUBLISH, public_facing=True),
        # Keeping the brand's Google Business Profile up to date (listing upkeep): an offer
        # or an update post, the opening hours (the week's, or one special day's) and a
        # photo from the library. Asked as the person who wants the change.
        ActionType(
            "content.listing_post",
            frozenset({"organic_social"}),
            _PUBLISH,
            public_facing=True,
            channels=_LISTING,
        ),
        ActionType(
            "content.listing_hours",
            frozenset({"organic_social"}),
            _PUBLISH,
            public_facing=True,
            channels=_LISTING,
        ),
        ActionType(
            "content.listing_photo",
            frozenset({"organic_social"}),
            _PUBLISH,
            public_facing=True,
            channels=_LISTING,
        ),
        ActionType("community.reply", frozenset({"community"}), _PUBLISH, public_facing=True),
        # A reply to a private message on Instagram or Messenger (First Hello part 4), asked
        # on the account's channel (mos.community.replies.gateway_channel). Code allows it
        # only inside Meta's windows: 24 hours, or 7 days for a person's reply (HUMAN_AGENT).
        ActionType(
            "community.message_reply",
            frozenset({"community"}),
            _PUBLISH,
            public_facing=True,
            channels=frozenset({"instagram", "facebook"}),
        ),
        # A reply in a community beyond the brand's own accounts (backlog 6.8.4): an agent's
        # runs alone only when routine (the community rule its module checks), at L5 too; the
        # module refuses it where the community allows no AI-written replies.
        ActionType(
            "community.external_reply",
            frozenset({"community"}),
            _PUBLISH,
            public_facing=True,
            routine_only=True,
        ),
        ActionType(
            "community.hide_comment", frozenset({"community"}), _PUBLISH, public_facing=True
        ),
        # A public reply to a review of the brand's listing or app (growth G.2.4).
        ActionType(
            "community.review_reply", frozenset({"community"}), _PUBLISH, public_facing=True
        ),
        ActionType(
            "email.send",
            frozenset({"website_seo"}),
            _PUBLISH,
            public_facing=True,
            batched=True,
            channels=_EMAIL,
        ),
        # One copy of a campaign's email to the person who asks, at their own sign-in address,
        # before it goes to anyone (subject "[Test] ..."): no customer sees it.
        ActionType("email.test_send", frozenset({"website_seo"}), _PUBLISH, channels=_EMAIL),
        ActionType(
            "whatsapp.broadcast",
            frozenset({"organic_social"}),
            _PUBLISH,
            public_facing=True,
            financial=True,
            spends=True,
            batched=True,
            channels=_WHATSAPP,
        ),
        # Submitting a message template for Meta's review (backlog 6.6.1): an external write,
        # seen by no customer; only an approved template is ever sent.
        ActionType(
            "whatsapp.template_submit", frozenset({"organic_social"}), _PUBLISH, channels=_WHATSAPP
        ),
        ActionType(
            "whatsapp.reply",
            frozenset({"community", "organic_social"}),
            _PUBLISH,
            public_facing=True,
            channels=_WHATSAPP,
        ),
        ActionType(
            "website.content_update",
            frozenset({"website_seo"}),
            _PUBLISH,
            public_facing=True,
            channels=_WEBSITE,
        ),
        ActionType(
            "website.publish_new_page",
            frozenset({"website_seo"}),
            _PUBLISH,
            public_facing=True,
            channels=_WEBSITE,
        ),
        # Telling search engines about a page that just went live (backlog 6.9.4): Search
        # Console resubmits the site's sitemap; IndexNow is told the page's address (with
        # the site's key file put on the site first). Nothing new is shown to anyone.
        ActionType(
            "website.sitemap_submit",
            frozenset({"website_seo"}),
            _PUBLISH,
            channels=frozenset({"organic_search"}),
        ),
        ActionType(
            "website.indexnow_notify", frozenset({"website_seo"}), _PUBLISH, channels=_WEBSITE
        ),
        ActionType(
            "ads.create_campaign",
            frozenset({"paid_media"}),
            _ADS,
            public_facing=True,
            financial=True,
            spends=True,
            never_routine=True,
        ),
        ActionType("ads.pause", frozenset({"paid_media"}), _ADS, financial=True, safety=True),
        # Turns a paused campaign on again within its days: what its launch reserved still
        # holds it, so it states no new spend.
        ActionType(
            "ads.resume", frozenset({"paid_media"}), _ADS, public_facing=True, financial=True
        ),
        ActionType(
            "ads.budget_change", frozenset({"paid_media"}), _ADS, financial=True, spends=True
        ),
        ActionType(
            "ads.creative_swap",
            frozenset({"paid_media"}),
            _ADS,
            public_facing=True,
            financial=True,
        ),
        ActionType(
            "ads.audience_change",
            frozenset({"paid_media"}),
            _ADS,
            public_facing=True,
            financial=True,
        ),
        # Starts a designed experiment and locks its design (backlog 8.1.2). Content
        # experiments only so far: their arms are posts, each published by its own
        # content.publish, so the start itself spends nothing and touches no platform.
        # Paid experiments (refused until 7.4.2 part 2) will reserve their spend through
        # each arm's ads.create_campaign.
        ActionType(
            "experiment.start",
            frozenset({"experimentation", "paid_media"}),
            "planning.write",
            needs_integration=False,
            never_routine=True,
            channels=frozenset(),
        ),
        ActionType(
            "strategy.revise",
            frozenset({"executive_strategy"}),
            "objectives.write",
            needs_integration=False,
            allow_from_level=5,
            # The strategy belongs to no channel.
            channels=frozenset(),
        ),
        ActionType(
            "calendar.revise_future",
            frozenset({"content_strategy"}),
            _PUBLISH,
            needs_integration=False,
            routine_only=True,
            # None on purpose: each request carries its calendar entry's channel
            # (planning/proposals.py), so that channel's setting does apply to it.
        ),
        # A month of calendar entries from the CMO planner's plan (backlog 3.4.3). Internal,
        # but a whole month at once: a person approves it below L5.
        ActionType(
            "calendar.plan_month",
            frozenset({"executive_strategy"}),
            "planning.write",
            needs_integration=False,
            never_routine=True,
            channels=frozenset(),
        ),
        # Creates or updates the brand's scored leads in its HubSpot or Zoho CRM (growth
        # EG.5): at most 100 contacts, matched by email, each with current email consent.
        # Seen by no customer; asked by a person who may manage contacts.
        ActionType(
            "integration.crm_sync",
            frozenset({"analytics"}),
            "contacts.manage",
            channels=frozenset({"crm"}),
        ),
        # The daily approval digest to one member of the team (backlog I.1.3), asked as that
        # person by their own schedule and sent by the platform's own sender, not a brand's
        # account. Seen by no customer; it holds what waits for that person and links that
        # decide nothing by themselves.
        ActionType(
            "email.approval_digest",
            frozenset({"governance"}),
            "approvals.decide",
            needs_integration=False,
            always_human=True,
            channels=_EMAIL,
        ),
        # The same digest as one WhatsApp template message from the product's own number
        # (backlog I.1.4). The product pays for it, so it spends none of the brand's money.
        ActionType(
            "whatsapp.approval_digest",
            frozenset({"governance"}),
            "approvals.decide",
            needs_integration=False,
            always_human=True,
            channels=_WHATSAPP,
        ),
        # The Daily Grow, the brand's morning page, by email to one member of the team who
        # asked for it, from the platform's own sender. Asked as that person by their own
        # schedule; seen by no customer; it holds the brand's numbers from yesterday.
        ActionType(
            "email.daily_grow",
            frozenset({"analytics"}),
            "analytics.read",
            needs_integration=False,
            always_human=True,
            channels=_EMAIL,
        ),
        ActionType(
            "integration.connect",
            frozenset({"governance"}),
            "integrations.manage",
            needs_integration=False,
            always_human=True,
        ),
        ActionType(
            "integration.revoke",
            frozenset({"governance"}),
            "integrations.manage",
            needs_integration=False,
            always_human=True,
        ),
    )
}
