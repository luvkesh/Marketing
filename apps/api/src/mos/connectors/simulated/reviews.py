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
from collections import Counter
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache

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
from mos.connectors.simulated.shared import shared_state

REVIEWS = "reviews"
REPLY = "community.review_reply"
MAX_WINDOW_DAYS = 90
# What a demo reviewer writes: something that happened on a trip, and how they end. Three
# stars and more hold no complaint word (``mos.reputation.service.COMPLAINT_WORDS``); half of
# the one-star stories name a refund or a court, which always goes to a person.
PLACES: dict[str, tuple[str, ...]] = {
    "trip": (
        "Munnar", "Jaipur", "Goa", "Srinagar", "Kochi", "Udaipur", "Manali", "Leh", "Varanasi",
        "Darjeeling", "Rishikesh", "Port Blair", "Coorg", "Mysuru", "Shillong", "Ooty", "Hampi",
    ),
    "flight": (
        "Goa", "Jaipur", "Kochi", "Srinagar", "Leh", "Udaipur", "Varanasi", "Port Blair",
        "Dubai", "Singapore", "Bangkok",
    ),
    "abroad": ("Dubai", "Singapore", "Bali", "Colombo", "Bangkok", "Phuket", "Kuala Lumpur"),
}  # fmt: skip
STORIES: dict[int, tuple[str, ...]] = {
    5: (
        "Booked our {trip} holiday for six in ten minutes. Tickets and hotel vouchers arrived "
        "before I had put the phone down.",
        "Our flight to {flight} was moved and they called us before we had even noticed.",
        "Visa papers for {abroad} were checked line by line. Ours came through in four days.",
        "Took my parents to {trip}. Wheelchair, meals and pickup were all arranged as asked.",
        "Compared three sites for {flight} and this was the clearest price, with nothing added "
        "at the end.",
        "The hotel in {trip} gave us a better room than the one we paid for.",
        "Support found us seats together to {flight} at no extra cost.",
        "First trip abroad for my mother, to {abroad}. She had every paper in one folder.",
        "Changed our {trip} dates twice in the app and it took a minute each time.",
        "The driver in {trip} waited an hour for our late train and did not ask for more.",
        "Found a {flight} fare on a Tuesday night that was gone everywhere else by morning.",
        "Our {trip} plan left the afternoons free. With two small children that was perfect.",
        "Lost my phone in {abroad}. They sent every ticket again within five minutes.",
        "Office trip to {trip} for thirty people, one invoice, no confusion.",
    ),
    4: (
        "Good fares to {flight} and an easy booking. The app was slow at the payment step.",
        "Smooth trip to {trip}. The hotel was as shown, the pickup 20 minutes late.",
        "Lovely stay in {trip}. I would have liked more vegetarian choices at breakfast.",
        "Our {abroad} days were well planned. The city tour started earlier than the plan said.",
        "Fair price for {flight}. The seat map took a few tries to load.",
        "Everything in {trip} was booked right. The voucher email landed in my spam folder.",
        "Nice homestay in {trip}. The last stretch of road was rougher than we expected.",
        "Quick visa help for {abroad}. One form had to be filled in twice.",
        "Good hotel in {trip}, close to everything. The lift was out for a day.",
        "The {flight} booking was quick. It took a call to add my frequent flyer number.",
        "Family of five in {trip}, two rooms side by side as asked. Check-in was slow.",
        "Clear plan for {abroad}, down to the metro stops. The hotel gym was closed.",
    ),
    3: (
        "The {trip} booking was fine, but changing the date took three calls.",
        "The price for {abroad} was fair. The hotel photos looked better than the room.",
        "{trip} was good, the bus to get there was not. It left an hour late.",
        "Got to {flight} and back as booked. The app logged me out twice on the way.",
        "The {trip} package is all right, though half the sights were shut that week.",
        "Decent fare to {flight}. Adding a bag later cost more than I thought it would.",
        "Our guide in {trip} knew a lot, but we had only an hour at each stop.",
        "{abroad} was fun. The airport transfer was a shared van with six stops.",
    ),
    2: (
        "The {trip} booking failed twice before it went through, and support took two days "
        "to reply.",
        "The {flight} fare went up by 900 rupees between search and checkout.",
        "The hotel in {trip} had no record of us. We waited two hours in the lobby.",
        "Our {abroad} pickup never came and we paid for a taxi ourselves.",
        "Asked for a window seat to {flight}, paid for it, and got the middle one.",
        "The {trip} plan had the wrong train number. We found out at the station.",
        "Four messages about our {abroad} dates and four copies of the same answer.",
        "The room in {trip} faced a building site. No one told us before we paid.",
    ),
    1: (
        "My {flight} flight was cancelled eleven days ago and I am still waiting for the refund.",
        "The {trip} hotel was shut for repairs and no one had told us. A lost weekend.",
        "Nobody answers about our {abroad} booking. I will go to consumer court over this.",
        "Charged twice for one {flight} ticket and nobody answers the phone.",
        "Paid for {abroad} and the refund they promised in a week has not come in a month.",
        "Our names were wrong on the {flight} tickets and the airline would not let us board.",
        "I cancelled {trip} the same day and still have no refund. Every call starts over.",
        "Missed our {abroad} connection because the booking had the wrong time on it.",
    ),
}
ENDINGS: dict[int, tuple[str, ...]] = {
    5: ("Will book again.", "", "Thank you!", "Already planning the next one.", "Five stars."),
    4: ("So four stars.", "", "Would still book again.", "Happy overall.", "A small thing."),
    3: ("Average.", "", "It could be smoother.", "Three stars for now.", "Not bad, not great."),
    2: ("Not happy.", "", "I expected better.", "Please fix this.", "It spoiled the first day."),
    1: ("Worst experience.", "", "Stay away.", "I want an answer.", "Very poor service."),
}
NAMES = (
    "Asha", "Rahul K.", "Priya", "Vikram S.", "Neha", "Arjun", "Meera J.", "Kabir",
    "Sunita R.", "Imran", "Lakshmi", "Dev P.", "Farah", "Joseph M.", "Ananya", "Harpreet",
    "Rohan D.", "Zoya", "Suresh", "Tanvi B.", "Aditya", "Nisha G.", "Manoj", "Kavya",
)  # fmt: skip
# An account gets fewer reviews than this a day.
MAX_A_DAY = 3
BLOCK_DAYS = 100
ROUNDS_A_BLOCK = 17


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


def _ratings_on(account_ref: str, day: date) -> tuple[int, ...]:
    """The stars given that day, one per review."""
    n = int(_unit(account_ref, day, "n") * MAX_A_DAY)
    return tuple(_rating(_unit(account_ref, day, i, "rating")) for i in range(n))


@lru_cache(maxsize=512)
def _turns(account_ref: str, block: int) -> dict[tuple[date, int], int]:
    """Which one of its rating each review of these ``BLOCK_DAYS`` days is (0, 1, 2…)."""
    turns: dict[tuple[date, int], int] = {}
    seen: Counter[int] = Counter()
    for n in range(BLOCK_DAYS):
        day = date.fromordinal(block * BLOCK_DAYS + n)
        for i, rating in enumerate(_ratings_on(account_ref, day)):
            turns[(day, i)] = seen[rating]
            seen[rating] += 1
    return turns


def _text(account_ref: str, day: date, i: int, rating: int) -> str:
    """The review's words. An account's reviews of one rating take the stories in turn, so
    one comes back only after all the others, and then with another place and ending: no
    text repeats within ``MAX_WINDOW_DAYS`` (tests/test_simulated_reviews.py)."""
    stories, endings = STORIES[rating], ENDINGS[rating]
    block = day.toordinal() // BLOCK_DAYS
    turn = _turns(account_ref, block)[(day, i)] + int(_unit(account_ref, rating, "start") * 1000)
    round_, story = divmod(turn, len(stories))
    # The lists' lengths share no factor, so place and ending move on together without
    # meeting again for a long time; a new block starts at another round.
    at = round_ + block * ROUNDS_A_BLOCK + story * 3
    places = {kind: names[at % len(names)] for kind, names in PLACES.items()}
    return f"{stories[story].format(**places)} {endings[at % len(endings)]}".strip()


@shared_state("_sent")
class SimulatedReviews:
    def __init__(self, spec: ReviewPlatform) -> None:
        self.spec = spec
        # The replies the twin was sent, by account and review: a read shows the last one,
        # as the platform does (the App Store keeps one response, Google one reply). Shared
        # between processes (``shared``), so the worker's sync sees the API's send.
        self._sent: dict[tuple[str, str], tuple[str, datetime]] = {}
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
        for i, rating in enumerate(_ratings_on(account_ref, day)):
            text = _text(account_ref, day, i, rating)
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
        for i, r in enumerate(found):
            ours = self._sent.get((account.account_ref, r.platform_review_id))
            if ours is not None:
                found[i] = replace(r, reply_text=ours[0], replied_at=ours[1])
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
        review = str(action.payload.get("review_ref", ""))
        self._sent[(account.account_ref, review)] = (text, datetime.now(UTC))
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
