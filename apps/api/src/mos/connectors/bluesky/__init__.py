"""Bluesky publishing connector (``bluesky``): text posts, with clickable links, on the
business's own Bluesky account. See README.md for the official pages it was built from.

Connected with a pasted app password (``TokenSignIn``): the person makes one in Bluesky's
Settings, Privacy and security, App passwords, and pastes it with their handle. The account
reference is the account's DID; only the app password is sealed in the vault. Each write
opens a short session (``com.atproto.server.createSession``) with it; reads need none.

The post's record key is ours: a TID made from the publication's own id (a UUIDv7, so its
time is when the publication was made) and the account. A send repeated after a lost
answer therefore names the same record, which Bluesky refuses to make twice, and
``find_published`` reads that record back (``resend="find"``).
"""

import hashlib
import re
from collections.abc import Mapping
from datetime import UTC, date, datetime
from uuid import UUID

import httpx
from pydantic import SecretStr

from mos.connectors.ratelimit import BucketSpec
from mos.connectors.sdk import (
    Account,
    AccountChoice,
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
    TokenField,
    TokenGrant,
    TokenSignIn,
    TransientError,
    Verification,
)

PLATFORM = "bluesky"
CHANNEL = "bluesky"
PRODUCT = "Bluesky"
# Bluesky's entryway: accounts hosted by Bluesky sign in and write here. Accounts on their
# own PDS are not reached yet (README).
BASE_URL = "https://bsky.social"
COLLECTION = "app.bsky.feed.post"
DOCS = (
    "https://docs.bsky.app/docs/get-started",
    "https://docs.bsky.app/docs/advanced-guides/posts",
    "https://docs.bsky.app/docs/advanced-guides/post-richtext",
    "https://docs.bsky.app/docs/advanced-guides/rate-limits",
    "https://atproto.com/specs/record-key",
    "https://atproto.com/specs/tid",
    "https://github.com/bluesky-social/atproto/blob/main/lexicons/com/atproto/repo/createRecord.json",
)
ACTIONS = ("content.publish", "content.delete")
# app.bsky.feed.post text: maxGraphemes 300, maxLength 3000 bytes. Counting code points is
# stricter than graphemes, so a text that passes here passes there.
MAX_TEXT = 300
MAX_BYTES = 3000
RETRY_SECONDS = 60.0
HANDLE = r"([a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
APP_PASSWORD_PATTERN = r"[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}"  # noqa: S105 - a shape, not one
DID = re.compile(r"did:(plc|web):[a-zA-Z0-9._:%-]{1,2000}")
TID = re.compile(r"[234567abcdefghij][234567abcdefghijklmnopqrstuvwxyz]{12}")
LINK = re.compile(r"https?://[^\s<>\"]+")
_B32 = "234567abcdefghijklmnopqrstuvwxyz"


def tid(value: int) -> str:
    """A 64-bit number (top bit 0) as a TID: 13 base32-sortable characters."""
    out = []
    for _ in range(13):
        out.append(_B32[value & 31])
        value >>= 5
    return "".join(reversed(out))


def record_key(account: Account, action: ApprovedAction) -> str:
    """The same publication sent from the same account names the same record. Its time is
    the publication's (UUIDv7: the first 48 bits are milliseconds); the rest comes from a
    hash, so two publications made in the same millisecond still differ."""
    made_for = str(action.payload.get("publication_id") or action.idempotency_key)
    digest = int.from_bytes(
        hashlib.sha256(f"{account.account_ref}|{made_for}".encode()).digest()[:8], "big"
    )
    try:
        made = UUID(made_for)
    except ValueError:
        made = None
    if made is not None and made.version == 7:
        micros = (made.int >> 80) * 1000 + digest % 1000
    else:
        micros = digest >> 11
    return tid(((micros & ((1 << 53) - 1)) << 10) | (digest & 1023))


def link_facets(text: str) -> list[dict[str, object]]:
    """Links in the text as rich-text facets (byte offsets of the UTF-8 text), so they can
    be clicked. Trailing punctuation is not part of a link."""
    facets: list[dict[str, object]] = []
    for match in LINK.finditer(text):
        url = match.group().rstrip(".,;:!?)]}'")
        start = len(text[: match.start()].encode())
        facets.append(
            {
                "index": {"byteStart": start, "byteEnd": start + len(url.encode())},
                "features": [{"$type": "app.bsky.richtext.facet#link", "uri": url}],
            }
        )
    return facets


def _error(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return ""
    return str(body.get("error", "")) if isinstance(body, dict) else ""


def _raise_for(response: httpx.Response, what: str) -> None:
    status = response.status_code
    if 200 <= status < 300:
        return
    if status == 401:
        raise AuthExpiredError(f"{PRODUCT} no longer accepts this app password ({what})")
    if status == 429:
        reset = response.headers.get("ratelimit-reset", "")
        wait = RETRY_SECONDS
        if reset.isdigit():
            wait = max(1.0, float(reset) - datetime.now(UTC).timestamp())
        raise RateLimitedError(min(wait, 86_400.0))
    if status >= 500:
        raise TransientError(f"{PRODUCT} is unavailable ({what}: {status})")
    name = _error(response)
    if name in {"AccountTakedown", "AccountDeactivated"}:
        raise AuthExpiredError(f"{PRODUCT} says the account can't post ({name})")
    raise PermanentError(f"{PRODUCT} refused the request ({what}: {status} {name})".rstrip())


def _json(response: httpx.Response, what: str) -> dict[str, object]:
    try:
        body = response.json()
    except ValueError:
        raise PermanentError(f"{PRODUCT} answered something unreadable ({what})") from None
    if not isinstance(body, dict):
        raise PermanentError(f"{PRODUCT} answered something unreadable ({what})")
    return body


def post_url(did: str, rkey: str) -> str:
    return f"https://bsky.app/profile/{did}/post/{rkey}"


class BlueskyConnector:
    profile = CapabilityProfile(
        platform=PLATFORM,
        version="1",
        channel=CHANNEL,
        simulated=False,
        sync_resources=(),
        metrics=(),
        actions=ACTIONS,
        docs=DOCS,
        docs_reviewed_on=date(2026, 12, 20),
        # Each write opens a session: createSession is 30 per 5 minutes (and 300 a day) per
        # account, the tightest documented limit; record writes are 5,000 points an hour.
        rate_limit=BucketSpec(capacity=10, refill_per_second=0.1),
        publishing=Publishing(
            formats=(PublishFormat("post", "api"),),
            edits=False,
            deletes=True,
            verified_by="reads the record back with com.atproto.repo.getRecord",
            resend="find",
        ),
        token_sign_in=TokenSignIn(
            fields=(
                TokenField(
                    "handle",
                    "Your Bluesky handle",
                    "Such as yourname.bsky.social, without the @.",
                    secret=False,
                    pattern=rf"@?{HANDLE}",
                ),
                TokenField(
                    "app_password",
                    "App password",
                    "Settings, Privacy and security, App passwords, Add App Password. Not your "
                    "sign-in password: an app password looks like abcd-efgh-ijkl-mnop.",
                    pattern=APP_PASSWORD_PATTERN,
                ),
            ),
            how_to="https://bsky.app/settings/app-passwords",
        ),
    )

    def __init__(self, http: httpx.AsyncClient | None = None, base_url: str = BASE_URL) -> None:
        self._http = http or httpx.AsyncClient(timeout=20.0, follow_redirects=False)
        self._base = base_url.rstrip("/")

    def _xrpc(self, method: str) -> str:
        return f"{self._base}/xrpc/{method}"

    async def _call(
        self,
        verb: str,
        method: str,
        what: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str] | None = None,
        body: Mapping[str, object] | None = None,
    ) -> httpx.Response:
        """One XRPC call. A network failure (no answer, a timeout) is transient: the record
        key makes a retried post safe, and a person connecting is told to try again
        instead of seeing a server error."""
        try:
            return await self._http.request(
                verb, self._xrpc(method), headers=headers, params=params, json=body
            )
        except httpx.TransportError as exc:
            raise TransientError(f"{PRODUCT} could not be reached ({what})") from exc

    async def _session(self, identifier: str, password: SecretStr | None) -> dict[str, object]:
        if password is None:
            raise AuthExpiredError(f"no {PRODUCT} app password was given for this call")
        response = await self._call(
            "POST",
            "com.atproto.server.createSession",
            "sign in",
            body={"identifier": identifier, "password": password.get_secret_value()},
        )
        _raise_for(response, "sign in")
        body = _json(response, "sign in")
        if not isinstance(body.get("accessJwt"), str) or not DID.fullmatch(str(body.get("did"))):
            raise PermanentError(f"{PRODUCT} did not say whose app password this is")
        return body

    async def _write_session(self, account: Account) -> tuple[str, dict[str, str]]:
        did = self._did(account)
        session = await self._session(did, account.access_token)
        if session["did"] != did:
            raise AuthExpiredError("the app password now belongs to another account")
        return did, {"Authorization": f"Bearer {session['accessJwt']}"}

    @staticmethod
    def _did(account: Account) -> str:
        if not DID.fullmatch(account.account_ref):
            raise PermanentError("this is not a Bluesky account reference")
        return account.account_ref

    async def token_account(self, fields: Mapping[str, str]) -> TokenGrant:
        handle = fields["handle"].strip().removeprefix("@").lower()
        password = SecretStr(fields["app_password"])
        session = await self._session(handle, password)
        shown = str(session.get("handle") or handle)
        return TokenGrant(AccountChoice(str(session["did"]), f"@{shown}"), password)

    async def verify_connection(self, account: Account) -> Health:
        try:
            await self._write_session(account)
        except (AuthExpiredError, PermanentError, TransientError, RateLimitedError) as exc:
            return Health(False, str(exc)[:300])
        return Health(True, f"{PRODUCT} accepted the app password")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        raise PermanentError(f"{PRODUCT} reports no numbers here yet")

    def _text(self, action: ApprovedAction) -> str:
        payload = action.payload
        fmt = str(payload.get("format", ""))
        if fmt != "post":
            raise PermanentError(f"{PRODUCT} does not publish {fmt or 'this format'} by API")
        if payload.get("media"):
            raise PermanentError(
                f"posts to {PRODUCT} made here carry text only for now; add pictures by hand"
            )
        copy = payload.get("copy")
        text = copy.get("text") if isinstance(copy, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise PermanentError("nothing to publish: the text is empty")
        if len(text) > MAX_TEXT or len(text.encode()) > MAX_BYTES:
            raise PermanentError(f"{PRODUCT} takes at most {MAX_TEXT} characters")
        return text

    async def _record(self, did: str, rkey: str) -> httpx.Response:
        return await self._call(
            "GET",
            "com.atproto.repo.getRecord",
            "read the post",
            params={"repo": did, "collection": COLLECTION, "rkey": rkey},
        )

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        if action.action_type not in ACTIONS:
            raise PermanentError(f"{PRODUCT} does not support {action.action_type}")
        if action.action_type == "content.delete":
            rkey = str(action.payload.get("platform_ref") or "")
            if not TID.fullmatch(rkey):
                raise PermanentError("no post to delete")
            did, headers = await self._write_session(account)
            response = await self._call(
                "POST",
                "com.atproto.repo.deleteRecord",
                "delete the post",
                headers=headers,
                body={"repo": did, "collection": COLLECTION, "rkey": rkey},
            )
            _raise_for(response, "delete the post")
            return ExecutionResult("succeeded", rkey, response.content)
        text = self._text(action)
        rkey = record_key(account, action)
        record: dict[str, object] = {
            "$type": COLLECTION,
            "text": text,
            "createdAt": datetime.now(UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
        }
        facets = link_facets(text)
        if facets:
            record["facets"] = facets
        did, headers = await self._write_session(account)
        response = await self._call(
            "POST",
            "com.atproto.repo.createRecord",
            "post",
            headers=headers,
            body={"repo": did, "collection": COLLECTION, "rkey": rkey, "record": record},
        )
        if response.status_code == 400 and (await self._record(did, rkey)).status_code == 200:
            # Our record key is taken: an earlier send of this publication made the post.
            return ExecutionResult("succeeded", rkey, response.content)
        _raise_for(response, "post")
        uri = str(_json(response, "post").get("uri", ""))
        if uri != f"at://{did}/{COLLECTION}/{rkey}":
            return ExecutionResult("unknown", None, response.content, "another record was made")
        return ExecutionResult("succeeded", rkey, response.content)

    async def read_post(self, account: Account, platform_ref: str) -> PostRead:
        did = self._did(account)
        response = await self._record(did, platform_ref)
        if response.status_code == 400 and _error(response) == "RecordNotFound":
            return PostRead(platform_ref, None, False, response.content)
        _raise_for(response, "read the post")
        return PostRead(platform_ref, post_url(did, platform_ref), True, response.content)

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        if result.status != "succeeded" or result.platform_ref is None:
            return Verification(False, f"execution {result.status}")
        read = await self.read_post(account, result.platform_ref)
        if action.action_type == "content.delete":
            if read.exists:
                return Verification(False, "the post is still there")
            return Verification(True, f"{PRODUCT} no longer returns the post")
        if not read.exists:
            return Verification(False, f"{PRODUCT} does not return this post")
        return Verification(True, f"read back from {PRODUCT}", read.url)

    async def find_published(
        self, account: Account, action: ApprovedAction
    ) -> ExecutionResult | None:
        if action.action_type != "content.publish":
            return None
        read = await self.read_post(account, record_key(account, action))
        if not read.exists:
            return None
        return ExecutionResult("succeeded", read.platform_ref, read.raw)
