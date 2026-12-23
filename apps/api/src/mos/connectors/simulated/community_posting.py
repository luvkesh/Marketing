"""Posting twins for communities beyond the brand's own accounts (backlog 6.8.4).

``simulated_reddit`` (a Reddit account of the brand's approved app) and
``simulated_discord`` (the brand's Discord app in a server that installed it) post a reply
to a thread, under the real channel keys ``reddit`` and ``discord``. They serve only demo
accounts and make no network calls. Like the real platforms, they take no idempotency key;
a reply is found again by the ``reply_id`` its payload names (``find_reply``), so an attempt
after a lost answer does not post twice. Replies live in this process's memory.

Payload of ``community.external_reply``: ``{reply_id, thread_ref, place, text}``. Refused:
an empty reply, one longer than the platform takes (Reddit 10,000 characters, Discord
2,000), or ``"simulate": "fail"``; ``"simulate": "unknown"`` posts and loses the answer.

Resource ``reply_metrics`` (backlog 6.8.5) reports each reply's lifetime numbers: Reddit its
score and the answers to it, Discord its reactions as the score (no answer count, so that
number is unavailable, never zero).
"""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    CapabilityProfile,
    ExecutionResult,
    Health,
    ObservationDraft,
    PermanentError,
    SyncResult,
    SyncWindow,
    Verification,
)
from mos.connectors.simulated.shared import shared_state

ACTION = "community.external_reply"
REPLY_METRICS = "reply_metrics"
REPLY_ENTITY = "community_reply"
# What each platform reports about a reply: Reddit its score and the replies to it; a
# Discord message its reactions (as the score) and no count of answers.
REPORTED = {"reddit": ("reply_score", "reply_answers"), "discord": ("reply_score",)}
LIMITS = {"reddit": 10_000, "discord": 2_000}
URL_BASE = "https://simulated.invalid"


@dataclass
class _Reply:
    ref: str
    reply_id: str
    account_ref: str
    thread_ref: str
    place: str
    text: str
    made_at: datetime


@dataclass
class _Platform:
    replies: dict[str, _Reply] = field(default_factory=dict)


@shared_state("_platform")
class SimulatedCommunityPoster:
    def __init__(self, channel: str) -> None:
        self.channel = channel
        self._platform = _Platform()
        self.profile = CapabilityProfile(
            platform=f"simulated_{channel}",
            version="2026-12-17",
            channel=channel,
            simulated=True,
            sync_resources=(REPLY_METRICS,),
            metrics=REPORTED[channel],
            actions=(ACTION,),
        )

    # For tests: what the simulated platform holds.

    def replies(self, account_ref: str, reply_id: str | None = None) -> list[str]:
        return [
            r.ref
            for r in self._platform.replies.values()
            if r.account_ref == account_ref and (reply_id is None or r.reply_id == reply_id)
        ]

    def reply_text(self, ref: str) -> str:
        return self._platform.replies[ref].text

    def url(self, reply: _Reply) -> str:
        if self.channel == "reddit":
            return f"{URL_BASE}/reddit/r/{reply.place}/comments/{reply.thread_ref}/_/{reply.ref}"
        return f"{URL_BASE}/discord/channels/{reply.place}/{reply.ref}"

    def _demo_only(self, account: Account) -> None:
        if account.realm != "demo":
            raise PermanentError("simulated connectors serve only the demo realm")

    async def verify_connection(self, account: Account) -> Health:
        if account.realm != "demo":
            return Health(False, "simulated connectors serve only the demo realm")
        return Health(True, f"simulated {self.channel} reachable")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        """Resource ``reply_metrics``: each reply made on the account up to the window's
        end, with its lifetime numbers as of that day (they grow with its age and come from
        its id, so a window reads the same numbers again)."""
        self._demo_only(account)
        if resource != REPLY_METRICS:
            raise PermanentError(f"unknown resource {resource!r}")
        rows = []
        for reply in self._platform.replies.values():
            made = reply.made_at.date()
            if reply.account_ref != account.account_ref or made > window.end:
                continue
            age = (window.end - made).days + 1
            seed = int(hashlib.sha256(reply.ref.encode()).hexdigest()[:8], 16)
            numbers = {"reply_score": min(age, 7) * (1 + seed % 9), "reply_answers": seed % 4}
            rows.append(
                {
                    "id": reply.ref,
                    "created": made.isoformat(),
                    "metrics": {k: v for k, v in numbers.items() if k in REPORTED[self.channel]},
                }
            )
        payload = {
            "platform": self.profile.platform,
            "account": account.account_ref,
            "resource": resource,
            "as_of": window.end.isoformat(),
            "replies": rows,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return SyncResult(raw, "application/json", tuple(self._parse(raw)))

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
                value=int(value),
                channel=self.channel,
                entity_type=REPLY_ENTITY,
                entity_id=row["id"],
            )
            for row in payload["replies"]
            for metric, value in row["metrics"].items()
        ]

    def find_reply(self, account: Account, reply_id: str) -> _Reply | None:
        for reply in self._platform.replies.values():
            if reply.account_ref == account.account_ref and reply.reply_id == reply_id:
                return reply
        return None

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        self._demo_only(account)
        if action.action_type != ACTION:
            raise PermanentError(f"{self.profile.platform} cannot {action.action_type}")
        payload = action.payload
        text = str(payload.get("text", "")).strip()
        reply_id = str(payload.get("reply_id", ""))
        if not text or not reply_id:
            raise PermanentError("a reply needs its text and reply_id")
        if len(text) > LIMITS[self.channel]:
            raise PermanentError(f"{self.channel} takes at most {LIMITS[self.channel]} characters")
        if payload.get("simulate") == "fail":
            raise PermanentError("the community refused the reply")
        found = self.find_reply(account, reply_id)
        if found is None:
            digest = hashlib.sha256(f"{account.account_ref}|{reply_id}".encode()).hexdigest()
            found = _Reply(
                ref=f"simx{digest[:12]}",
                reply_id=reply_id,
                account_ref=account.account_ref,
                thread_ref=str(payload.get("thread_ref", "")),
                place=str(payload.get("place", "")),
                text=text,
                made_at=datetime.now(UTC),
            )
            self._platform.replies[found.ref] = found
        raw = json.dumps({"id": found.ref, "thread": found.thread_ref}).encode()
        if payload.get("simulate") == "unknown":
            return ExecutionResult("unknown", None, b"", "no answer")
        return ExecutionResult("succeeded", found.ref, raw)

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        self._demo_only(account)
        reply = self._platform.replies.get(result.platform_ref or "")
        if reply is None:
            return Verification(False, "the platform's read does not return the reply")
        return Verification(True, "read back from the thread", self.url(reply))
