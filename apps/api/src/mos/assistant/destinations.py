"""Pages the assistant may send a person to, in plain words (the destination catalogue).

Keys are the web app's brand page segments (``apps/web/lib/nav.ts``) and a few of their
sub-pages (``apps/web/app/o/[org]/b/[brand]/...``), except Ask: the chat itself, which the
person is already in. Permissions mirror the navigation (``permission`` in nav.ts): a
page without one opens for every member, and a page with one opens for whoever holds it,
in a built-in role or the organization's own. Some pages show one record (a budget, a campaign); a
record id must have that page's shape, and the reply check also wants the tools to have
shown it (a model never makes up an id).

``check`` is the deterministic gate: an unknown key, a page the person's rights cannot open,
or a record page without a valid record is dropped, with the reason kept on the message.
"""

import re
from dataclasses import dataclass
from typing import Any, Final, Literal
from uuid import UUID

RecordShape = Literal["uuid", "agent", "number"]

_EVERYONE: Final = None
_PEOPLE_DATA: Final = "contacts.read"
_EXPORT: Final = "org.export"
_AUDIT: Final = "audit.read"
_AGENT_ID: Final = re.compile(r"^(cmo|d\d{1,2})\.[a-z][a-z0-9_]{1,59}$")


@dataclass(frozen=True)
class Destination:
    key: str
    description: str
    # The permission it needs; None: every member (as in nav.ts).
    permission: str | None = _EVERYONE
    # "{id}" is replaced by the record id; None: the page shows no single record.
    record_path: str | None = None
    record: RecordShape = "uuid"
    # The page needs a record (it does not exist without one).
    record_required: bool = False

    def opens_for(self, permissions: frozenset[str]) -> bool:
        return self.permission is None or self.permission in permissions

    def path(self, record_id: str | None) -> str:
        if record_id is not None and self.record_path is not None:
            return self.record_path.replace("{id}", record_id)
        return self.key

    def fits(self, record_id: str) -> bool:
        match self.record:
            case "uuid":
                try:
                    UUID(record_id)
                except ValueError:
                    return False
                return True
            case "agent":
                return bool(_AGENT_ID.match(record_id))
            case _:
                return record_id.isdigit() and len(record_id) <= 9


def _d(*args: Any, **kwargs: Any) -> Destination:
    return Destination(*args, **kwargs)


DESTINATIONS: Final[dict[str, Destination]] = {
    d.key: d
    for d in (
        _d("home", "Home: what needs your attention today and how the brand is doing."),
        _d(
            "daily",
            "The Daily Grow: the business on one page each morning: yesterday's numbers, "
            "money, where sales came from, what waits for you and today's plan.",
        ),
        _d(
            "approvals",
            "Approvals: things the AI asked to do that wait for a person to say yes or no.",
        ),
        _d(
            "autonomy",
            "Autonomy: how much the AI may do on its own for each kind of work, from only "
            "suggesting to acting alone. Raising a level needs a second sign-in.",
        ),
        _d(
            "pauses",
            "Pause switches: stop the AI's outside actions (posting, sending, ads) at once, "
            "and start them again. Starting again needs a second sign-in.",
        ),
        _d(
            "policies",
            "Policy rules: rules every AI action is checked against, such as quiet hours or "
            "words never to use. Changing them needs a second sign-in.",
        ),
        _d(
            "budgets",
            "Budgets: the most that may be spent on ads and messages, per day, month or "
            "campaign. Making or loosening one is for the owner, with a second sign-in.",
            record_path="budgets/{id}",
        ),
        _d(
            "workflows",
            "Workflows: work in progress, step by step, and what waits on whom.",
            record_path="workflows/{id}",
        ),
        _d(
            "workforce",
            "AI workforce: the AI agents, what each one does, how well it did in its tests, "
            "and its recent work.",
            record_path="workforce/{id}",
            record="agent",
        ),
        _d(
            "company",
            "Company profile: the facts about the business the AI works from.",
        ),
        _d(
            "guidelines",
            "Brand guidelines: tone of voice, and words to use and to avoid.",
        ),
        _d(
            "claims",
            "Approved claims: the statements and figures marketing may use, with their proof.",
        ),
        _d(
            "assets",
            "Assets: images, videos and documents, with their licences.",
            record_path="assets/{id}",
        ),
        _d("catalog", "Products: the products and services you sell."),
        _d(
            "languages",
            "Languages and markets: the languages you write in, and where you sell with "
            "each market's currency.",
        ),
        _d("audiences", "Audiences: the groups of customers you want to reach."),
        _d(
            "academy",
            "Academy: a short video course in digital marketing, channel by channel, and "
            "videos on using AutoGrow X.",
        ),
        _d(
            "how-it-works",
            "How it works: the steps from connecting an account to results for each "
            "channel, and which work live.",
        ),
        _d(
            "objectives",
            "Objectives: the goals marketing works towards and how each is measured.",
            record_path="objectives/{id}",
        ),
        _d("knowledge", "Knowledge: documents you uploaded and what was read from them."),
        _d(
            "knowledge/facts",
            "Business facts: facts read from your documents, to confirm or correct.",
        ),
        _d("knowledge/search", "Search your uploaded documents."),
        _d(
            "research",
            "Research: sources and findings about your market, competitors and customers.",
        ),
        _d(
            "research/questions",
            "Research questions: questions you asked the research agent, and its answers.",
            record_path="research/questions/{id}",
        ),
        _d(
            "research/search-queries",
            "Search queries: what people typed on Google before they found you (Search "
            "Console reports).",
            record_path="research/search-queries/{id}",
        ),
        _d("research/website", "Read your own website into research."),
        _d(
            "opportunities",
            "Opportunities: ideas worth acting on, scored, from research and rising searches.",
        ),
        _d(
            "opportunities/suggestions",
            "Opportunity ideas the AI suggested, waiting for a person to accept or reject.",
            record_path="opportunities/suggestions/{id}",
        ),
        _d("strategy", "Strategy: the marketing strategy and its versions."),
        _d("campaigns", "Campaigns: the brand's campaigns and what belongs to each."),
        _d(
            "calendar",
            "Calendar: what will be posted or sent, and when.",
            record_path="calendar/{id}",
        ),
        _d(
            "festivals",
            "Festivals and seasons: holidays, festivals, travel seasons and sales to plan "
            "posts around, and when to start.",
        ),
        _d(
            "calendar/plans",
            "Monthly plans: calendar plans the AI drafted, waiting for a person to approve.",
            record_path="calendar/plans/{id}",
        ),
        _d(
            "schedules",
            "Scheduled tasks: routine work that runs by itself, such as a weekly results "
            "summary, a check for rising searches or a research question; run, pause or "
            "remove them.",
        ),
        _d("studio", "Studio: briefs, writing and checking content, and getting it ready."),
        _d("studio/publishing", "Publishing: posts scheduled or published, and their status."),
        _d(
            "videos",
            "Video maker: plan short videos with a hook first, people in them, and cuts for "
            "Shorts, Reels and posts.",
        ),
        _d(
            "clips",
            "Clip Mine: upload one long video (a talk, podcast or webinar) and get short "
            "vertical clips with an opening line and captions.",
        ),
        _d("trends", "Trends: searches rising on your site and the pages made from them."),
        _d(
            "radar",
            "Spark Radar: what is taking off in your field, and why, with opening lines to "
            "build your next videos on.",
        ),
        _d(
            "competitors",
            "Competitors: their prices, pages, posts and ads you watch, and what changed.",
        ),
        _d(
            "inbox",
            "Inbox: comments, WhatsApp messages, reviews and community threads waiting for "
            "you, most urgent first.",
        ),
        _d(
            "community",
            "Community: comments people left on your posts, with suggested replies.",
        ),
        _d(
            "reviews",
            "Reviews: what customers say on Google and the app stores, and your replies.",
        ),
        _d(
            "review-magnet",
            "Review Magnet: after every order, each customer is asked for a Google review "
            "with a one-tap link, the same way for everyone.",
        ),
        _d(
            "praise-posts",
            "Praise Posts: happy customers' reviews, with their yes, as post pictures and a "
            "wall of love for your website.",
        ),
        _d(
            "listing",
            "Google listing: offers, opening hours and photos on your Google Business Profile.",
        ),
        _d(
            "map-grid",
            "Map Grid: where you come on Google Maps, street by street around your shop, for the "
            "words customers search.",
        ),
        _d(
            "conversations",
            "Community threads: forum and group threads that mention you, with suggested replies.",
        ),
        _d("creators", "Creators: influencers who fit your brand, and messages for you to send."),
        _d(
            "fan-photos",
            "Fan photos: customers' own posts about you, shared only once the person says yes.",
        ),
        _d(
            "team-sharing",
            "Team Megaphone: approved posts your team can share from their own accounts, each "
            "with their own link, and who brought in clicks.",
        ),
        _d(
            "website",
            "Website: your sites and the changes waiting to go live.",
            record_path="website/{id}",
        ),
        _d(
            "ai-search",
            "AI search: whether ChatGPT, Gemini, Perplexity, Claude and DeepSeek name you when "
            "customers ask, and what to fix.",
        ),
        _d(
            "page-tests",
            "Page tests: a page of your site against new versions, and which gets more enquiries.",
        ),
        _d(
            "website/seo",
            "Search suggestions for one site: better page titles and descriptions for Google "
            "(SEO, search engine optimisation).",
            record_path="website/{id}/seo",
            record_required=True,
        ),
        _d(
            "contacts",
            "Contacts: people's email addresses and phone numbers, and whether they agreed to "
            "hear from you.",
            permission=_PEOPLE_DATA,
            record_path="contacts/{id}",
        ),
        _d(
            "leads",
            "Lead Hunter: finds people who may buy among those already talking to you, sorts "
            "them from just watching to ready to buy, with scores and reasons.",
            permission=_PEOPLE_DATA,
        ),
        _d(
            "email",
            "Email: email campaigns and how they did.",
            record_path="email/{id}",
        ),
        _d(
            "whatsapp",
            "WhatsApp: message templates and broadcasts.",
            record_path="whatsapp/{id}",
        ),
        _d(
            "ads",
            "Ads: paid campaigns on Google and Meta, what they spent and the decisions made.",
            record_path="ads/{id}",
        ),
        _d(
            "analytics",
            "Analytics: your numbers over time (visits, clicks, sales), with where each came from.",
        ),
        _d(
            "reports",
            "Saved reports: results summaries that scheduled tasks saved, each with its "
            "numbers for a week or month and where they came from.",
            record_path="reports/{id}",
        ),
        _d(
            "sales",
            "Sales: orders and leads sent from your shop or a spreadsheet, revenue after "
            "refunds, and the keys your shop signs with.",
        ),
        _d(
            "money",
            "Money: ad spend, sales after refunds, sales for every rupee spent on ads (ROAS) "
            "and on all marketing (MER), the cost to win a new customer (CAC) and what is left "
            "after costs.",
        ),
        _d(
            "payment-links",
            "Payment links: a UPI link and QR code for each offer, post or poster, and the "
            "money each one brought in.",
        ),
        _d(
            "tracked-links",
            "Links and bio page: a tracked link to your website for each post or poster, the "
            "clicks each one got, and one page of links for an Instagram bio.",
        ),
        _d(
            "quizzes",
            'Quizzes: a short quiz such as "Which trip suits you?" that gives each person a '
            "result and asks for their email or number, with offers only if they tick a box.",
        ),
        _d(
            "giveaways",
            "Lucky Draw: a giveaway on a post where people enter free by commenting, the entry "
            "rules checked in code and a fair winner anyone can check.",
        ),
        _d(
            "voice",
            "What customers say: themes in comments, WhatsApp messages and reviews, counted.",
        ),
        _d("costs", "Costs: what the AI's work cost, against the monthly limit."),
        _d(
            "plan",
            "Plan and usage: your plan's limits on people, brands, AI spend and posts, and how "
            "much of each is used.",
        ),
        _d(
            "integrations",
            "Integrations: connect or disconnect accounts such as Google, Meta, your website "
            "and email.",
        ),
        _d("team", "Team: who has access and their roles; invite people."),
        _d("alerts", "Alerts: what is waiting for you, and how to add the app to your phone."),
        _d(
            "preferences",
            "Preferences: light, dark or auto theme, the app's language, and the "
            "organization's default currency.",
        ),
        _d(
            "export",
            "Export & delete: download all your data, or delete the organization.",
            permission=_EXPORT,
        ),
        _d("audit", "Audit log: every change, who made it and when.", permission=_AUDIT),
        _d(
            "policies/versions",
            "One version of the policy rules.",
            record_path="policies/versions/{id}",
            record="number",
            record_required=True,
        ),
    )
}


@dataclass(frozen=True)
class Checked:
    """A destination that passed, or why it was dropped."""

    destination: dict[str, Any] | None
    dropped: list[dict[str, str]]


# Why ``check`` drops a page (the web app has a sentence for each; a test checks it).
DROP_REASONS: Final = frozenset(
    {
        "unknown_page",
        "role_cannot_open",
        "page_has_no_record",
        "record_id_invalid",
        "record_id_not_read",
        "record_required",
    }
)


def _drop(key: str, reason: str) -> dict[str, str]:
    return {"kind": "destination", "key": key[:80], "reason": reason}


def for_permissions(permissions: frozenset[str]) -> list[Destination]:
    """The pages a person with these permissions can open, in catalogue order."""
    return [d for d in DESTINATIONS.values() if d.opens_for(permissions)]


def check(
    key: str,
    record_id: str | None,
    permissions: frozenset[str],
    *,
    record_read: bool = True,
    prefill: dict[str, Any] | None = None,
) -> Checked:
    """``record_read``: the tools showed the record id in this turn."""
    found = DESTINATIONS.get(key)
    if found is None:
        return Checked(None, [_drop(key, "unknown_page")])
    if not found.opens_for(permissions):
        return Checked(None, [_drop(key, "role_cannot_open")])
    dropped: list[dict[str, str]] = []
    if record_id is not None:
        if found.record_path is None:
            dropped.append(_drop(key, "page_has_no_record"))
            record_id = None
        elif not found.fits(record_id):
            dropped.append(_drop(key, "record_id_invalid"))
            record_id = None
        elif not record_read:
            dropped.append(_drop(key, "record_id_not_read"))
            record_id = None
    if found.record_required and record_id is None:
        return Checked(None, [*dropped, _drop(key, "record_required")])
    body: dict[str, Any] = {"key": key, "record_id": record_id, "path": found.path(record_id)}
    if prefill:
        body["prefill"] = prefill
    return Checked(body, dropped)
