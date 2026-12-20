"""Review twins (growth backlog G.2.1): stand-ins for Google Business Profile, Google Play
and the App Store. No network calls; demo accounts only.

What the real platforms allow (read 2026-12-17, docs/ENGINEERING_BACKLOG.md "Growth
additions"), and the twins do the same:
- Google Play returns only reviews with text, created or changed in the last 7 days, and a
  reply has at most 350 characters of plain text;
- the App Store keeps at most one response per review (a new one replaces it);
- Google Business Profile replies with ``PUT …/reviews/{id}/reply``; its API needs Google's
  approval of the project first.

Each twin returns the same reviews for the same account and day, so a second read finds them
again. About one review in six is a complaint, one in twenty names a refund or a court.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    CapabilityProfile,
    ExecutionResult,
    Health,
    PermanentError,
    RateLimitedError,
    ReviewRead,
    SyncResult,
    SyncWindow,
    Verification,
)
from mos.connectors.simulated import listing

REVIEWS = "reviews"
REPLY = "community.review_reply"
MAX_WINDOW_DAYS = 90
TEXTS = {
    5: (
        "Booked a Munnar trip for six of us in ten minutes. Tickets and hotel vouchers "
        "arrived before I had put the phone down.",
        "Our flight was moved and they called us before we had even noticed. Will book again.",
        "Priya on the support chat found us seats together at no extra cost. Thank you!",
    ),
    4: (
        "Good fares and an easy booking. The app was slow at the payment step, so four stars.",
        "Smooth trip to Jaipur. Hotel was as shown. Airport pickup was 20 minutes late.",
    ),
    3: (
        "Booking was fine, but changing the date took three calls.",
        "The price was fair. The hotel photos looked better than the room.",
    ),
    2: (
        "Booking failed twice before it went through, and support took two days to reply.",
        "The fare went up by 900 rupees between search and checkout. Not happy.",
    ),
    1: (
        "My flight was cancelled eleven days ago and I am still waiting for the refund.",
        "Worst experience. Nobody answers. I will go to consumer court over this booking.",
        "Charged twice for one ticket and nobody answers the phone.",
    ),
}
NAMES = ("Asha", "Rahul K.", "Priya", "Vikram S.", "Neha", "Arjun", "Meera J.", "Kabir")


@dataclass(frozen=True)
class ReviewPlatform:
    platform: str
    channel: str
    name: str
    # Days back the platform returns reviews (Google Play: 7); None for any window.
    max_age_days: int | None
    # The longest reply, in characters, where the platform's docs state one.
    max_reply: int | None
    docs: tuple[str, ...]
    needs: str
    # It also keeps the business listing up to date (posts, hours, photos): listing.py.
    listing: bool = False


PLATFORMS: tuple[ReviewPlatform, ...] = (
    ReviewPlatform(
        "simulated_google_business",
        "google_business",
        "Google Business Profile (simulated)",
        None,
        None,
        (
            "https://developers.google.com/my-business/content/review-data",
            "https://developers.google.com/my-business/reference/rest/v4/accounts.locations.localPosts",
            "https://developers.google.com/my-business/reference/businessinformation/rest/v1/accounts.locations",
            "https://developers.google.com/my-business/reference/rest/v4/accounts.locations.media",
            "https://developers.google.com/my-business/content/sunset-dates",
        ),
        "Google Business Profile API access (an application; the profile verified for 60 "
        "days), then an OAuth client with the business.manage scope",
        listing=True,
    ),
    ReviewPlatform(
        "simulated_google_play",
        "google_play",
        "Google Play (simulated)",
        7,
        350,
        ("https://developers.google.com/android-publisher/reply-to-reviews",),
        "a Google Play service account with the Play Console's Reply to reviews permission",
    ),
    ReviewPlatform(
        "simulated_app_store",
        "app_store",
        "App Store (simulated)",
        None,
        None,
        ("https://developer.apple.com/documentation/appstoreconnectapi/customer-review-responses",),
        "an App Store Connect API key with a role that may respond to reviews",
    ),
)


def _unit(*parts: object) -> float:
    digest = hashlib.sha256("|".join(map(str, parts)).encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def _rating(u: float) -> int:
    if u < 0.10:
        return 1
    if u < 0.17:
        return 2
    if u < 0.27:
        return 3
    if u < 0.52:
        return 4
    return 5


class SimulatedReviews:
    def __init__(self, spec: ReviewPlatform) -> None:
        self.spec = spec
        self.profile = CapabilityProfile(
            platform=spec.platform,
            version="1",
            channel=spec.channel,
            simulated=True,
            sync_resources=(REVIEWS,),
            metrics=(),
            actions=(REPLY, *listing.ACTIONS) if spec.listing else (REPLY,),
            docs=spec.docs,
            docs_reviewed_on=date(2026, 12, 19) if spec.listing else date(2026, 12, 17),
        )

    def _demo_only(self, account: Account) -> None:
        if account.realm != "demo":
            raise PermanentError("simulated connectors serve only the demo realm")

    async def verify_connection(self, account: Account) -> Health:
        if account.realm != "demo":
            return Health(False, "simulated connectors serve only the demo realm")
        return Health(True, f"{self.spec.name} reachable")

    def reviews_on(self, account_ref: str, day: date) -> list[ReviewRead]:
        out = []
        for i in range(int(_unit(account_ref, day, "n") * 3)):
            u = _unit(account_ref, day, i, "rating")
            rating = _rating(u)
            texts = TEXTS[rating]
            text = texts[int(_unit(account_ref, day, i, "text") * len(texts))]
            at = datetime.combine(day, time(9 + i * 3, 15), tzinfo=UTC)
            replied = rating == 5 and _unit(account_ref, day, i, "replied") < 0.3
            out.append(
                ReviewRead(
                    platform_review_id=f"rv_{hashlib.sha256(f'{account_ref}|{day}|{i}'.encode()).hexdigest()[:16]}",
                    rating=rating,
                    text=text,
                    author_name=NAMES[int(_unit(account_ref, day, i, "who") * len(NAMES))],
                    reviewed_at=at,
                    reply_text="Thank you!" if replied else None,
                    replied_at=at + timedelta(hours=2) if replied else None,
                    language="en",
                )
            )
        return out

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        self._demo_only(account)
        if resource != REVIEWS:
            raise PermanentError(f"unknown resource {resource!r}")
        if window.days > MAX_WINDOW_DAYS:
            raise PermanentError(f"at most {MAX_WINDOW_DAYS} days per sync")
        if account.account_ref.endswith(":rate_limited"):
            raise RateLimitedError(30)
        start = window.start
        if self.spec.max_age_days is not None:
            # Google Play returns only the last week's reviews, whatever was asked.
            start = max(start, datetime.now(UTC).date() - timedelta(days=self.spec.max_age_days))
        found: list[ReviewRead] = []
        day = start
        while day <= window.end:
            found += self.reviews_on(account.account_ref, day)
            day += timedelta(days=1)
        payload = {
            "platform": self.profile.platform,
            "account": account.account_ref,
            "reviews": [
                {
                    "id": r.platform_review_id,
                    "rating": r.rating,
                    "text": r.text,
                    "author": r.author_name,
                    "at": r.reviewed_at.isoformat(),
                    "reply": r.reply_text,
                }
                for r in found
            ],
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return SyncResult(raw, "application/json", (), reviews=tuple(found))

    def _ref(self, account: Account, action: ApprovedAction) -> str:
        if self.spec.listing and action.action_type in listing.ACTIONS:
            return listing.ref(account.account_ref, action)
        review = str(action.payload.get("review_ref", ""))
        digest = hashlib.sha256(
            f"{account.account_ref}|{review}|{action.payload.get('text')}".encode()
        )
        return "reply_" + digest.hexdigest()[:16]

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        self._demo_only(account)
        if self.spec.listing and action.action_type in listing.ACTIONS:
            return listing.execute(account.account_ref, action)
        if action.action_type != REPLY:
            raise PermanentError(f"{action.action_type} is not supported")
        text = str(action.payload.get("text", ""))
        if self.spec.max_reply is not None and len(text) > self.spec.max_reply:
            raw = json.dumps({"error": "reply too long"}).encode()
            return ExecutionResult(
                "failed", None, raw, f"a reply has at most {self.spec.max_reply} characters"
            )
        if action.payload.get("simulate") == "unknown":
            return ExecutionResult("unknown", None, b"", "simulated timeout after send")
        ref = self._ref(account, action)
        raw = json.dumps({"id": ref, "review": action.payload.get("review_ref")}).encode()
        return ExecutionResult("succeeded", ref, raw)

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        if result.status != "succeeded" or result.platform_ref != self._ref(account, action):
            return Verification(False, f"execution {result.status}")
        if action.action_type in listing.ACTIONS:
            return Verification(True, "the listing read back shows it")
        return Verification(True, "the review shows the reply")


def twins() -> tuple[SimulatedReviews, ...]:
    return tuple(SimulatedReviews(p) for p in PLATFORMS)
