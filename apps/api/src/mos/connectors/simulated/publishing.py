"""Simulated publishing twins for each social platform (backlog 5.4.1).

A twin stands in for one platform's publishing API, under the platform key
``simulated_<channel>`` and the real channel key, so an approved Instagram adaptation can be
published end to end before Meta approves our app. Twins serve only the demo realm, make no
network calls, and mirror the real platform's publishing capabilities (formats, edits,
deletes, caps and prices) as read in its official docs on 2026-12-14.

Like the real platforms, a twin takes no client idempotency key: every send makes a new
post. That is what lets tests show that the engine, not the platform, prevents duplicates.
Posts live in this process's memory (``sent`` and ``posts`` read them in tests); a restarted
worker starts with an empty platform, which only matters for demo data.

A post belongs to what was sent: the payload's ``publication_id`` when there is one (every
attempt to publish a publication sends it), else the action's idempotency key.

Failure injection for tests and demos, by payload ``"simulate"`` or by the account
reference's last ``:`` part (``demo-ig:unknown``):

- ``auth_expired`` or ``rate_limited``: every send raises that;
- ``fail``: refused; ``unknown``: the post is made but the answer is lost;
- ``lost_once``: the first send never arrives and its answer is lost;
- ``transient_once``: the first send raises a transient error before arriving.
"""

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    AuthExpiredError,
    CapabilityProfile,
    ExecutionResult,
    Health,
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

ACTIONS = ("content.publish", "content.edit_published", "content.delete")
FAILURES = frozenset(
    {"auth_expired", "rate_limited", "fail", "unknown", "lost_once", "transient_once"}
)
# Reserved for documentation and tests (RFC 2606): never resolves, so a simulated link can
# never be mistaken for a real post.
URL_BASE = "https://simulated.invalid"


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
    """What a send is for: its publication, or else its idempotency key."""
    publication = action.payload.get("publication_id")
    return str(publication) if publication else action.idempotency_key


def _failure(account: Account, action: ApprovedAction) -> str | None:
    simulate = action.payload.get("simulate")
    if isinstance(simulate, str):
        return simulate
    suffix = account.account_ref.rpartition(":")[2]
    return suffix if ":" in account.account_ref and suffix in FAILURES else None


@dataclass
class _Post:
    ref: str
    account_ref: str
    sent_as: str
    format: str
    copy: dict[str, Any]
    media: int
    created_at: datetime
    edits: int = 0
    deleted: bool = False


@dataclass
class _Platform:
    posts: dict[str, _Post] = field(default_factory=dict)
    sends: Counter[tuple[str, str]] = field(default_factory=Counter)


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
            sync_resources=(),
            metrics=(),
            actions=tuple(
                a
                for a in ACTIONS
                if a == "content.publish"
                or (a == "content.edit_published" and PUBLISHING[channel].edits)
                or (a == "content.delete" and PUBLISHING[channel].deletes)
            ),
            publishing=PUBLISHING[channel],
        )

    # What the simulated platform holds, for tests.

    def sent(self, account_ref: str, sent_as: str) -> int:
        """How many times this publication (or action) was sent to the platform."""
        return self._platform.sends[(account_ref, sent_as)]

    def posts(self, account_ref: str, sent_as: str | None = None) -> list[str]:
        """The live posts on an account (made for one publication or action, if given),
        oldest first."""
        return [
            p.ref
            for p in self._platform.posts.values()
            if p.account_ref == account_ref
            and not p.deleted
            and (sent_as is None or p.sent_as == sent_as)
        ]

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
        raise PermanentError("this simulated platform only publishes")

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
        digest = hashlib.sha256(f"{account.account_ref}|{_sent_as(action)}|{n}".encode())
        post = _Post(
            ref=f"sim{self.channel}_{digest.hexdigest()[:16]}",
            account_ref=account.account_ref,
            sent_as=_sent_as(action),
            format=fmt,
            copy=dict(copy),
            media=len(media) if isinstance(media, list) else 0,
            created_at=datetime.now(UTC),
        )
        self._platform.posts[post.ref] = post
        return post

    def _own(self, account: Account, ref: object) -> _Post:
        post = self._platform.posts.get(str(ref))
        if post is None or post.account_ref != account.account_ref:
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
        key = (account.account_ref, _sent_as(action))
        self._platform.sends[key] += 1
        n = self._platform.sends[key]
        if simulate == "fail":
            raw = json.dumps({"error": "simulated rejection"}).encode()
            return ExecutionResult("failed", None, raw, "simulated rejection")
        if simulate == "lost_once" and n == 1:
            return ExecutionResult("unknown", None, b"", "simulated timeout before arrival")
        if simulate == "transient_once" and n == 1:
            raise TransientError("simulated 503")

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
        refs = self.posts(account.account_ref, _sent_as(action))
        if not refs:
            return None
        post = self._platform.posts[refs[0]]
        return ExecutionResult("succeeded", post.ref, self._answer(post, "found"))

    async def read_post(self, account: Account, platform_ref: str) -> PostRead:
        self._demo_only(account)
        post = self._platform.posts.get(platform_ref)
        if post is None or post.account_ref != account.account_ref or post.deleted:
            return PostRead(platform_ref, None, False, b'{"error":"not found"}')
        return PostRead(post.ref, self.url(post.ref), True, self._answer(post))


TWINS: tuple[str, ...] = tuple(PUBLISHING)
