"""Simulated publishing twins for each social platform (backlog 5.4.1).

A twin stands in for one platform's publishing API, under the platform key
``simulated_<channel>`` and the real channel key, so an approved Instagram adaptation can be
published end to end before Meta approves our app. Twins serve only the demo realm, make no
network calls, and mirror the real platform's publishing capabilities (formats, edits,
deletes, caps and prices) as read in its official docs on 2026-12-14.

Like the real platforms, a twin takes no client idempotency key: every send makes a new
post. That is what lets tests show that the engine, not the platform, prevents duplicates.
Posts live in the twin's state, shared by every process through Redis (``shared.py``;
``sent`` and ``posts`` read them in tests).

A post belongs to what was sent: the payload's ``publication_id`` when there is one (every
attempt to publish a publication sends it), else the action's idempotency key.

Failure injection for tests and demos, by payload ``"simulate"`` or by the account
reference's last ``:`` part (``demo-ig:unknown``):

- ``auth_expired`` or ``rate_limited``: every send raises that;
- ``fail``: refused; ``unknown``: the post is made but the answer is lost;
- ``lost_once``: the first send never arrives and its answer is lost;
- ``transient_once``: the first send raises a transient error before arriving.

Post metrics (backlog 5.5.1): resource ``post_metrics`` reports each live post made in the
window, with its lifetime numbers as of the window's last day (grain ``lifetime``, entity
``post``). The numbers grow with the post's age and are generated from its id and that day,
so the same window reads the same numbers; about one post in eight takes off (three
times the engagements and clicks). As platforms do, a twin reports only what its
platform does (Instagram reports no link clicks) and now and then withholds a number,
which measurement stores as withheld: missing is never zero. Resource ``post_comments``
(backlog 5.6.1) reports the comments people left on the account's live posts on the
window's days, drawn from a small set of questions, praise, complaints, spam and messages
a person must answer. Account references ending in
``:rate_limited`` or ``:auth_expired`` fail syncs the same way.
"""

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    AuthExpiredError,
    CapabilityProfile,
    CommentDraft,
    ExecutionResult,
    Health,
    ObservationDraft,
    PermanentError,
    PostRead,
    PublishFormat,
    Publishing,
    RateLimitedError,
    SyncResult,
    SyncWindow,
    TransientError,
    Verification,
)
from mos.connectors.simulated.shared import names_ref, shared_state, tenant_ref
from mos.core.text_length import length

ACTIONS = (
    "content.publish",
    "content.edit_published",
    "content.delete",
    "community.reply",
    "community.message_reply",
)
# A reply to a comment, or to a private message (Instagram and Facebook twins only).
REPLIES = ("community.reply", "community.message_reply")
# The longest reply each platform takes (X counts a reply as a post).
REPLY_LIMIT: dict[str, int] = {
    "instagram": 2200,
    "facebook": 8000,
    "linkedin": 1250,
    "x": 280,
    "youtube": 10000,
}
FAILURES = frozenset(
    {"auth_expired", "rate_limited", "fail", "unknown", "lost_once", "transient_once"}
)
POST_METRICS = "post_metrics"
POST_COMMENTS = "post_comments"
POST_ENTITY = "post"
# What people write under a travel brand's posts, by kind; a twin draws from these. The
# last kinds name what a person must answer (docs/AUTONOMY_POLICY.md section 4).
COMMENTS: dict[str, tuple[str, ...]] = {
    "question": (
        "How much is a return flight to Shimla in the second week of July, for two?",
        "Do you have direct flights from Pune to Srinagar, or only via Delhi?",
        "Is breakfast included in the hill station packages? Travelling with two kids.",
    ),
    "praise": (
        "Loved our Munnar trip, thank you! The tea estate stay was the best part.",
        "Booked our Goa trip through you last year. Everything was on time. Doing it again.",
        "These photos are beautiful. Is this the Valley of Flowers?",
    ),
    "complaint": (
        "I paid yesterday and my booking confirmation never arrived. Please check.",
        "The app keeps failing at payment. Tried three cards since morning.",
    ),
    "spam": (
        "Earn 50000 a week from home, DM me",
        "Follow back for follow back",
    ),
    "escalate": (
        "I want a refund for my cancelled flight or I will go to the consumer court.",
        "I am a journalist writing about delayed refunds, please contact me.",
    ),
}
COMMENTERS = ("Asha R", "Vikram S", "Neha P", "Rahul K", "Meera D", "Arjun T")
# Private messages to the practice Instagram account and Facebook Page (First Hello part 4),
# read like the real ones (resource ``messages``): none to two new chats a day.
MESSAGES = "messages"
DM_CHANNELS = {"instagram": "instagram_dm", "facebook": "messenger"}
DMS: tuple[str, ...] = (
    "Hi! Is the Goa monsoon package still on for next month?",
    "Thank you so much, the trip was perfect!",
    "Can you tell me the price for two people to Manali?",
    "I was charged twice for my booking, I want a refund.",
    "Can I talk to a person please?",
    "Do you have anything for a family of four in May?",
)
# What each platform reports for one post: Instagram's media insights have no link clicks.
REPORTED: dict[str, tuple[str, ...]] = {
    "instagram": ("impressions", "reach", "engagements"),
    "facebook": ("impressions", "reach", "engagements", "clicks"),
    "linkedin": ("impressions", "reach", "engagements", "clicks"),
    "x": ("impressions", "engagements", "clicks"),
    "youtube": ("impressions", "engagements", "clicks"),
}
# Post numbers keep changing for weeks: scheduled syncs read the last four weeks again.
SETTLEMENT_DAYS = 28
# Reserved for documentation and tests (RFC 2606): never resolves, so a simulated link can
# never be mistaken for a real post.
URL_BASE = "https://simulated.invalid"


def _unit(*parts: str) -> float:
    """A stable number in [0, 1) for the given parts."""
    digest = hashlib.sha256("|".join(parts).encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def _api(*formats: str) -> tuple[PublishFormat, ...]:
    return tuple(PublishFormat(f, "api") for f in formats)


# What each platform's publishing API does, as documented (docs/INTEGRATION_MATRIX.md and
# the Phase 5 notes in docs/ENGINEERING_BACKLOG.md, read 2026-12-14).
PUBLISHING: dict[str, Publishing] = {
    "instagram": Publishing(
        formats=_api("post", "carousel", "reel", "story"),
        # Captions cannot be edited by API (only comments on or off); whole posts can be
        # deleted with instagram_manage_contents.
        edits=False,
        deletes=True,
        verified_by="reads the media back by id and takes its permalink",
        daily_cap=100,
    ),
    "facebook": Publishing(
        formats=_api("post", "video", "reel", "story"),
        platform_scheduling=True,
        edits=True,
        deletes=True,
        verified_by="reads the post back by id and takes its permalink_url",
    ),
    "linkedin": Publishing(
        formats=(
            *_api("post", "video", "document"),
            PublishFormat(
                "article",
                "assisted",
                "LinkedIn's API cannot publish long-form articles; a person posts it.",
            ),
        ),
        edits=True,
        deletes=True,
        verified_by="reads the post back by its URN",
    ),
    "x": Publishing(
        formats=_api("post", "thread"),
        edits=False,
        deletes=True,
        verified_by="reads the post back by id",
        post_cost_nanos=15_000_000,
        post_with_link_cost_nanos=200_000_000,
    ),
    "youtube": Publishing(
        formats=(
            *_api("video", "short"),
            PublishFormat(
                "live", "assisted", "Live streams are run by a person in YouTube Studio."
            ),
        ),
        platform_scheduling=True,
        edits=True,
        deletes=True,
        verified_by="reads the video back with videos.list",
        project_daily_cap=100,
    ),
}


def _sent_as(action: ApprovedAction) -> str:
    """What a send is for: its publication, reply or change to a post, or else its
    idempotency key."""
    for key in ("publication_id", "reply_id", "change_id"):
        made_for = action.payload.get(key)
        if made_for:
            return str(made_for)
    return action.idempotency_key


def _failure(account: Account, action: ApprovedAction) -> str | None:
    simulate = action.payload.get("simulate")
    if isinstance(simulate, str):
        return simulate
    suffix = account.account_ref.rpartition(":")[2]
    return suffix if ":" in account.account_ref and suffix in FAILURES else None


@dataclass
class _Post:
    ref: str
    # The account's tenant_ref (organization, brand, Account ID), never the bare Account ID.
    account_ref: str
    sent_as: str
    format: str
    copy: dict[str, Any]
    media: int
    created_at: datetime
    edits: int = 0
    deleted: bool = False


@dataclass
class _Reply:
    """The account's reply to a comment on one of its posts."""

    ref: str
    account_ref: str  # tenant_ref, as on _Post
    sent_as: str
    post_ref: str
    comment_ref: str
    text: str
    created_at: datetime
    # A private reply: the customer it went to, and whether it carried Meta's HUMAN_AGENT tag.
    to: str | None = None
    human_agent: bool = False


@dataclass
class _Platform:
    posts: dict[str, _Post] = field(default_factory=dict)
    replies: dict[str, _Reply] = field(default_factory=dict)
    # By (tenant_ref, what the send is for).
    sends: Counter[tuple[str, str]] = field(default_factory=Counter)


@shared_state("_platform", edits=("reset", "backdate"))
class SimulatedPublisher:
    """The twin of one platform's publishing API."""

    def __init__(self, channel: str) -> None:
        self.channel = channel
        self._platform = _Platform()
        self.profile = CapabilityProfile(
            platform=f"simulated_{channel}",
            version="1",
            channel=channel,
            simulated=True,
            sync_resources=(POST_METRICS, POST_COMMENTS)
            + ((MESSAGES,) if channel in DM_CHANNELS else ()),
            fast_resources=(POST_COMMENTS,) + ((MESSAGES,) if channel in DM_CHANNELS else ()),
            metrics=REPORTED[channel],
            actions=tuple(
                a
                for a in ACTIONS
                if a in ("content.publish", "community.reply")
                or (a == "community.message_reply" and channel in DM_CHANNELS)
                or (a == "content.edit_published" and PUBLISHING[channel].edits)
                or (a == "content.delete" and PUBLISHING[channel].deletes)
            ),
            publishing=PUBLISHING[channel],
            settlement_days=SETTLEMENT_DAYS,
        )

    # What the simulated platform holds, for tests.

    def sent(self, account_ref: str, sent_as: str) -> int:
        """How many times this publication (or action) was sent to the platform."""
        return sum(
            n
            for (ref, made_for), n in self._platform.sends.items()
            if made_for == sent_as and names_ref(ref, account_ref)
        )

    def posts(self, account_ref: str, sent_as: str | None = None) -> list[str]:
        """The live posts on an account (made for one publication or action, if given),
        oldest first."""
        return [
            p.ref
            for p in self._platform.posts.values()
            if names_ref(p.account_ref, account_ref)
            and not p.deleted
            and (sent_as is None or p.sent_as == sent_as)
        ]

    def replies(self, account_ref: str, sent_as: str | None = None) -> list[str]:
        """The account's replies (made for one reply request, if given), oldest first."""
        return [
            r.ref
            for r in self._platform.replies.values()
            if names_ref(r.account_ref, account_ref) and (sent_as is None or r.sent_as == sent_as)
        ]

    def reply_text(self, ref: str) -> str:
        return self._platform.replies[ref].text

    def reply_to(self, ref: str) -> tuple[str | None, bool]:
        """A private reply's customer and whether it was tagged HUMAN_AGENT."""
        reply = self._platform.replies[ref]
        return reply.to, reply.human_agent

    def backdate(self, ref: str, days: int) -> None:
        """Make a post older, for tests that read the days after it went out."""
        post = self._platform.posts[ref]
        post.created_at -= timedelta(days=days)

    def reset(self) -> None:
        self._platform = _Platform()

    # The connector contract.

    def _demo_only(self, account: Account) -> None:
        if account.realm != "demo":
            raise PermanentError("simulated connectors serve only the demo realm")

    def url(self, ref: str) -> str:
        return f"{URL_BASE}/{self.channel}/{ref}"

    async def verify_connection(self, account: Account) -> Health:
        if account.realm != "demo":
            return Health(False, "simulated connectors serve only the demo realm")
        return Health(True, f"simulated {self.channel} reachable")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        self._demo_only(account)
        if resource not in self.profile.sync_resources:
            raise PermanentError(f"unknown resource {resource!r}")
        suffix = account.account_ref.rpartition(":")[2] if ":" in account.account_ref else ""
        if suffix == "rate_limited":
            raise RateLimitedError(60)
        if suffix == "auth_expired":
            raise AuthExpiredError("simulated sign-in expired")
        if resource == POST_COMMENTS:
            return self._comments(account, window)
        if resource == MESSAGES:
            return self._messages(account, window)
        as_of = window.end
        rows = [
            {
                "id": post.ref,
                "created": post.created_at.date().isoformat(),
                "metrics": self._post_numbers(post, as_of),
            }
            for post in self._platform.posts.values()
            if post.account_ref == tenant_ref(account)
            and not post.deleted
            and window.start <= post.created_at.date() <= window.end
        ]
        payload = {
            "platform": self.profile.platform,
            "account": account.account_ref,
            "resource": resource,
            "as_of": as_of.isoformat(),
            "posts": rows,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return SyncResult(raw, "application/json", tuple(self._parse(raw)))

    def _comments(self, account: Account, window: SyncWindow) -> SyncResult:
        """The comments people left on the account's live posts on the window's days: none
        to three a day per post, drawn from the post's id and the day."""
        rows: list[dict[str, Any]] = []
        now = datetime.now(UTC)
        for post in self._platform.posts.values():
            if post.account_ref != tenant_ref(account) or post.deleted:
                continue
            first = max(post.created_at.date(), window.start)
            for offset in range((window.end - first).days + 1):
                day = first + timedelta(days=offset)
                for n in range(int(_unit(post.ref, day.isoformat(), "count") * 4)):
                    comment = self._comment(post, day, n)
                    # Only what was written after the post and before now.
                    if post.created_at <= datetime.fromisoformat(comment["created"]) <= now:
                        rows.append(comment)
        payload = {
            "platform": self.profile.platform,
            "account": account.account_ref,
            "resource": POST_COMMENTS,
            "window": [window.start.isoformat(), window.end.isoformat()],
            "comments": rows,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return SyncResult(raw, "application/json", (), tuple(self._parse_comments(raw)))

    def _messages(self, account: Account, window: SyncWindow) -> SyncResult:
        """Private messages on the window's days: none to two chats a day, each with one to
        two messages, drawn from the account and the day (never after now)."""
        rows: list[dict[str, Any]] = []
        now = datetime.now(UTC)
        ref = tenant_ref(account)
        for offset in range(window.days):
            day = window.start + timedelta(days=offset)
            for chat in range(int(_unit(ref, day.isoformat(), "chats") * 3)):
                rows.extend(self._chat(ref, day, chat, now))
        payload = {
            "platform": self.profile.platform,
            "account": account.account_ref,
            "resource": MESSAGES,
            "channel": DM_CHANNELS[self.channel],
            "window": [window.start.isoformat(), window.end.isoformat()],
            "messages": rows,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return SyncResult(raw, "application/json", (), tuple(self._parse_messages(raw)))

    def _chat(self, ref: str, day: date, chat: int, now: datetime) -> list[dict[str, Any]]:
        key = (ref, day.isoformat(), str(chat))
        name = COMMENTERS[int(_unit(*key, "who") * len(COMMENTERS))]
        person = f"simu_{hashlib.sha256(name.encode()).hexdigest()[:10]}"
        conversation = f"simt_{hashlib.sha256(f'{ref}|{person}'.encode()).hexdigest()[:16]}"
        rows = []
        for n in range(1 + int(_unit(*key, "n") * 2)):
            at = datetime.combine(day, time(9), UTC) + timedelta(
                minutes=int(_unit(*key, str(n), "at") * 600) + n
            )
            if at > now:
                continue
            digest = hashlib.sha256(f"{ref}|{day}|{chat}|{n}|m".encode()).hexdigest()
            rows.append(
                {
                    "id": f"simm_{digest[:16]}",
                    "chat": conversation,
                    "from": {"id": person, "name": name},
                    "text": DMS[int(_unit(*key, str(n), "text") * len(DMS))],
                    "created": at.isoformat(),
                }
            )
        return rows

    def _parse_messages(self, raw: bytes) -> list[CommentDraft]:
        body = json.loads(raw)
        return [
            CommentDraft(
                platform_comment_id=m["id"],
                post_ref=m["chat"],
                author_ref=m["from"]["id"],
                author_name=m["from"]["name"],
                text=m["text"],
                commented_at=datetime.fromisoformat(m["created"]),
                channel=body["channel"],
            )
            for m in body["messages"]
        ]

    def _comment(self, post: _Post, day: date, n: int) -> dict[str, Any]:
        def unit(part: str) -> float:
            return _unit(post.ref, day.isoformat(), str(n), part)

        kinds = sorted(COMMENTS)
        kind = kinds[int(unit("kind") * len(kinds))]
        texts = COMMENTS[kind]
        name = COMMENTERS[int(unit("author") * len(COMMENTERS))]
        at = datetime.combine(day, time(9), UTC) + timedelta(minutes=int(unit("at") * 600))
        digest = hashlib.sha256(f"{post.ref}|{day}|{n}".encode()).hexdigest()
        return {
            "id": f"simc_{digest[:16]}",
            "post": post.ref,
            "from": {"id": f"simu_{hashlib.sha256(name.encode()).hexdigest()[:10]}", "name": name},
            "text": texts[int(unit("text") * len(texts))],
            "created": at.isoformat(),
        }

    def _parse_comments(self, raw: bytes) -> list[CommentDraft]:
        """Comments come from the stored payload, never from anywhere else."""
        return [
            CommentDraft(
                platform_comment_id=c["id"],
                post_ref=c["post"],
                author_ref=c["from"]["id"],
                author_name=c["from"]["name"],
                text=c["text"],
                commented_at=datetime.fromisoformat(c["created"]),
            )
            for c in json.loads(raw)["comments"]
        ]

    def _post_numbers(self, post: _Post, as_of: date) -> dict[str, int | None]:
        def unit(*parts: str) -> float:
            digest = hashlib.sha256("|".join((post.ref, *parts)).encode()).digest()
            return int.from_bytes(digest[:8], "big") / 2**64

        # Most of a post's audience arrives in its first days.
        age = (as_of - post.created_at.date()).days + 1
        grown = min(1.0, 0.45 + 0.1 * age)
        impressions = int((800 + unit("impressions") * 9_200) * grown)
        numbers: dict[str, int | None] = {
            "impressions": impressions,
            "reach": int(impressions * (0.6 + 0.3 * unit("reach"))),
            "engagements": int(impressions * (0.01 + 0.05 * unit("engagements"))),
            "clicks": int(impressions * (0.002 + 0.012 * unit("clicks"))),
        }
        # About one post in eight takes off, as real accounts' best posts do: people engage
        # and click about three times as often (hero content, backlog 7.3).
        if unit("breakout") < 1 / 8:
            numbers["engagements"] = 3 * (numbers["engagements"] or 0)
            numbers["clicks"] = 3 * (numbers["clicks"] or 0)
        reported: dict[str, int | None] = {
            k: v for k, v in numbers.items() if k in REPORTED[self.channel]
        }
        # About one read in twelve the platform withholds reach, as real ones sometimes do.
        if "reach" in reported and unit(as_of.isoformat(), "withheld") < 1 / 12:
            reported["reach"] = None
        return reported

    def _parse(self, raw: bytes) -> list[ObservationDraft]:
        """Observations come from the stored payload, never from anywhere else."""
        payload = json.loads(raw)
        as_of = date.fromisoformat(payload["as_of"])
        return [
            ObservationDraft(
                metric_key=metric,
                period_start=date.fromisoformat(row["created"]),
                period_end=as_of,
                grain="lifetime",
                value=None if value is None else int(value),
                value_status="present" if value is not None else "withheld",
                channel=self.channel,
                entity_type=POST_ENTITY,
                entity_id=row["id"],
            )
            for row in payload["posts"]
            for metric, value in row["metrics"].items()
        ]

    def _answer(self, post: _Post, status: str = "ok") -> bytes:
        body = {"id": post.ref, "permalink": self.url(post.ref), "status": status}
        return json.dumps(body, sort_keys=True).encode()

    def _post(self, account: Account, action: ApprovedAction, n: int) -> _Post:
        payload = action.payload
        fmt = str(payload.get("format", ""))
        support = self.profile.publishing.format(fmt) if self.profile.publishing else None
        if support is None or support.mode != "api":
            raise PermanentError(f"{self.channel} does not publish {fmt or 'this format'} by API")
        copy = payload.get("copy")
        if not isinstance(copy, dict) or not copy:
            raise PermanentError("nothing to publish: the copy is empty")
        media = payload.get("media") or []
        digest = hashlib.sha256(f"{tenant_ref(account)}|{_sent_as(action)}|{n}".encode())
        post = _Post(
            ref=f"sim{self.channel}_{digest.hexdigest()[:16]}",
            account_ref=tenant_ref(account),
            sent_as=_sent_as(action),
            format=fmt,
            copy=dict(copy),
            media=len(media) if isinstance(media, list) else 0,
            created_at=datetime.now(UTC),
        )
        self._platform.posts[post.ref] = post
        return post

    def _reply(self, account: Account, action: ApprovedAction, n: int) -> _Reply:
        payload = action.payload
        if action.action_type == "community.message_reply":
            # A private message's reply goes to the customer of its chat, as Meta's Send API.
            if not action.recipient:
                raise PermanentError("no customer to answer: the message has no sender id")
            on = str(payload.get("post_ref") or "")
            if not on:
                raise PermanentError("no chat to answer in")
        else:
            post = self._own(account, payload.get("post_ref"))
            if post.deleted:
                raise PermanentError("the post was deleted")
            on = post.ref
        comment = payload.get("comment_ref")
        text = payload.get("text")
        if not isinstance(comment, str) or not comment:
            raise PermanentError("no comment to reply to")
        if not isinstance(text, str) or not text.strip():
            raise PermanentError("nothing to say: the reply is empty")
        if action.action_type == "community.message_reply":
            # Meta's Send API: Instagram 1,000 bytes of UTF-8, Messenger under 2,000 characters.
            most = 1000 if self.channel == "instagram" else 1999
            size = len(text.encode()) if self.channel == "instagram" else len(text)
            if size > most:
                raise PermanentError(f"a private reply takes at most {most} characters")
        weighted = length(text, "x_weighted") if self.channel == "x" else len(text)
        if weighted > REPLY_LIMIT[self.channel]:
            raise PermanentError(f"a reply takes at most {REPLY_LIMIT[self.channel]} characters")
        digest = hashlib.sha256(f"{tenant_ref(account)}|{_sent_as(action)}|{n}|r".encode())
        reply = _Reply(
            ref=f"simr_{digest.hexdigest()[:16]}",
            account_ref=tenant_ref(account),
            sent_as=_sent_as(action),
            post_ref=on,
            comment_ref=comment,
            text=text,
            created_at=datetime.now(UTC),
            to=action.recipient if action.action_type == "community.message_reply" else None,
            human_agent=payload.get("human_agent") is True,
        )
        self._platform.replies[reply.ref] = reply
        return reply

    def _reply_answer(self, reply: _Reply, status: str = "ok") -> bytes:
        body = {"id": reply.ref, "parent": reply.comment_ref, "status": status}
        return json.dumps(body, sort_keys=True).encode()

    def reply_url(self, reply: _Reply) -> str:
        return f"{self.url(reply.post_ref)}?comment={reply.ref}"

    def _own(self, account: Account, ref: object) -> _Post:
        post = self._platform.posts.get(str(ref))
        if post is None or post.account_ref != tenant_ref(account):
            raise PermanentError("the platform has no such post on this account")
        return post

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        self._demo_only(account)
        if action.action_type not in self.profile.actions:
            raise PermanentError(f"{self.channel} does not support {action.action_type}")
        simulate = _failure(account, action)
        if simulate == "auth_expired":
            raise AuthExpiredError("simulated sign-in expired")
        if simulate == "rate_limited":
            raise RateLimitedError(60)
        key = (tenant_ref(account), _sent_as(action))
        self._platform.sends[key] += 1
        n = self._platform.sends[key]
        if simulate == "fail":
            raw = json.dumps({"error": "simulated rejection"}).encode()
            return ExecutionResult("failed", None, raw, "simulated rejection")
        if simulate == "lost_once" and n == 1:
            return ExecutionResult("unknown", None, b"", "simulated timeout before arrival")
        if simulate == "transient_once" and n == 1:
            raise TransientError("simulated 503")

        if action.action_type in REPLIES:
            reply = self._reply(account, action, n)
            if simulate == "unknown":
                return ExecutionResult("unknown", None, b"", "simulated timeout after send")
            return ExecutionResult("succeeded", reply.ref, self._reply_answer(reply))
        if action.action_type == "content.publish":
            post = self._post(account, action, n)
            if simulate == "unknown":
                return ExecutionResult("unknown", None, b"", "simulated timeout after send")
            return ExecutionResult("succeeded", post.ref, self._answer(post))
        post = self._own(account, action.payload.get("platform_ref"))
        if action.action_type == "content.delete":
            post.deleted = True
            return ExecutionResult("succeeded", post.ref, self._answer(post, "deleted"))
        if post.deleted:
            raise PermanentError("the post was deleted")
        copy = action.payload.get("copy")
        if not isinstance(copy, dict) or not copy:
            raise PermanentError("nothing to change: the copy is empty")
        post.copy = dict(copy)
        post.edits += 1
        return ExecutionResult("succeeded", post.ref, self._answer(post, "edited"))

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        if result.status != "succeeded" or result.platform_ref is None:
            return Verification(False, f"execution {result.status}")
        if action.action_type in REPLIES:
            reply = self._platform.replies.get(result.platform_ref)
            if reply is None or reply.account_ref != tenant_ref(account):
                return Verification(False, "the platform does not return this reply")
            # A private reply has no public address.
            url = None if action.action_type == "community.message_reply" else self.reply_url(reply)
            return Verification(True, "read back from the simulated platform", url)
        read = await self.read_post(account, result.platform_ref)
        if action.action_type == "content.delete":
            if read.exists:
                return Verification(False, "the post is still there")
            return Verification(True, "the platform no longer returns the post")
        if not read.exists:
            return Verification(False, "the platform does not return this post")
        return Verification(True, "read back from the simulated platform", read.url)

    async def find_published(
        self, account: Account, action: ApprovedAction
    ) -> ExecutionResult | None:
        self._demo_only(account)
        if action.action_type in REPLIES:
            made = self.replies(tenant_ref(account), _sent_as(action))
            if not made:
                return None
            reply = self._platform.replies[made[0]]
            return ExecutionResult("succeeded", reply.ref, self._reply_answer(reply, "found"))
        refs = self.posts(tenant_ref(account), _sent_as(action))
        if not refs:
            return None
        post = self._platform.posts[refs[0]]
        return ExecutionResult("succeeded", post.ref, self._answer(post, "found"))

    async def read_post(self, account: Account, platform_ref: str) -> PostRead:
        self._demo_only(account)
        post = self._platform.posts.get(platform_ref)
        if post is None or post.account_ref != tenant_ref(account) or post.deleted:
            return PostRead(platform_ref, None, False, b'{"error":"not found"}')
        return PostRead(post.ref, self.url(post.ref), True, self._answer(post))


TWINS: tuple[str, ...] = tuple(PUBLISHING)
