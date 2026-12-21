"""LINE Official Account connector (``line``): a text message to every friend of the
business's LINE Official Account (Messaging API broadcast). See README.md for the official
pages it was built from.

Connected by pasting a long-lived channel access token (LINE Developers Console, the
channel's Messaging API tab). The account reference is the bot's user id; only the token is
sealed.

Each broadcast carries our ``X-Line-Retry-Key``, a UUID made from the account and the
publication: sending again within 24 hours answers 409 with the first request's id instead
of sending twice (``resend="same_key"``). Messages count against the account's monthly
target limit, which LINE enforces itself (429 "You have reached your monthly limit."); any
paid additional messages are capped by the business in LINE Official Account Manager.
A broadcast can't be read back, edited or deleted: LINE's acceptance is the verification
(``read_back=False``).
"""

import json
import uuid
from collections.abc import Mapping
from datetime import date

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

PLATFORM = "line"
CHANNEL = "line"
PRODUCT = "LINE"
BASE_URL = "https://api.line.me"
DOCS = (
    "https://developers.line.biz/en/reference/messaging-api/#send-broadcast-message",
    "https://developers.line.biz/en/reference/messaging-api/#get-bot-info",
    "https://developers.line.biz/en/reference/messaging-api/#rate-limits",
    "https://developers.line.biz/en/docs/messaging-api/retrying-api-request/",
    "https://developers.line.biz/en/docs/messaging-api/text-character-count/",
    "https://developers.line.biz/en/docs/messaging-api/pricing/",
)
ACTIONS = ("content.publish",)
MAX_TEXT = 5000
RETRY_SECONDS = 120.0
TOKEN_PATTERN = r"[A-Za-z0-9+/=]{100,400}"  # noqa: S105 - a shape, not one
USER_ID = r"U[0-9a-f]{32}"
# Our own namespace for retry keys (a fixed random UUID).
RETRY_NAMESPACE = uuid.UUID("6f0f9f5e-2b0c-4b8e-9d3a-5e1c2a7b8d40")


def retry_key(account: Account, action: ApprovedAction) -> str:
    """The same publication sent from the same account carries the same key."""
    made_for = action.payload.get("publication_id") or action.idempotency_key
    return str(uuid.uuid5(RETRY_NAMESPACE, f"{account.account_ref}|{made_for}"))


def utf16_length(text: str) -> int:
    """LINE counts text in UTF-16 code units (an emoji is often two)."""
    return len(text.encode("utf-16-le")) // 2


def _message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return ""
    return str(body.get("message", ""))[:200] if isinstance(body, dict) else ""


def _raise_for(response: httpx.Response, what: str) -> None:
    status = response.status_code
    if 200 <= status < 300:
        return
    if status == 401:
        raise AuthExpiredError(f"{PRODUCT} no longer accepts this channel access token ({what})")
    if status == 429:
        reason = _message(response)
        if "monthly limit" in reason:
            raise PermanentError(
                f"{PRODUCT} says this month's messages are used up; raise the limit in LINE "
                "Official Account Manager"
            )
        raise RateLimitedError(RETRY_SECONDS)
    if status >= 500:
        raise TransientError(f"{PRODUCT} is unavailable ({what}: {status})")
    raise PermanentError(f"{PRODUCT} refused it ({what}: {status} {_message(response)})".rstrip())


class LineConnector:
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
        # Broadcast: 60 requests per hour per channel.
        rate_limit=BucketSpec(capacity=3, refill_per_second=1 / 60),
        publishing=Publishing(
            formats=(PublishFormat("post", "api"),),
            edits=False,
            deletes=False,
            verified_by="LINE's acceptance of the broadcast (200, or 409 for our retry key)",
            resend="same_key",
            read_back=False,
        ),
        token_sign_in=TokenSignIn(
            fields=(
                TokenField(
                    "token",
                    "Channel access token",
                    "LINE Developers Console, your Messaging API channel, Messaging API tab: "
                    "issue a channel access token (long-lived) and copy it.",
                    pattern=TOKEN_PATTERN,
                ),
            ),
            how_to="https://developers.line.biz/en/docs/basics/channel-access-token/",
        ),
    )

    def __init__(self, http: httpx.AsyncClient | None = None, base_url: str = BASE_URL) -> None:
        self._http = http or httpx.AsyncClient(timeout=20.0, follow_redirects=False)
        self._base = base_url.rstrip("/")

    @staticmethod
    def _auth(token: SecretStr | None) -> dict[str, str]:
        if token is None:
            raise AuthExpiredError(f"no {PRODUCT} channel access token was given for this call")
        return {"Authorization": f"Bearer {token.get_secret_value()}"}

    async def _request(
        self,
        method: str,
        path: str,
        token: SecretStr | None,
        what: str,
        headers: Mapping[str, str] | None = None,
        body: object = None,
    ) -> httpx.Response:
        try:
            return await self._http.request(
                method,
                f"{self._base}{path}",
                headers={**self._auth(token), **(headers or {})},
                json=body,
            )
        except httpx.HTTPError:
            raise TransientError(f"{PRODUCT} did not answer ({what})") from None

    async def _bot(self, token: SecretStr | None) -> dict[str, object]:
        response = await self._request("GET", "/v2/bot/info", token, "read the account")
        _raise_for(response, "read the account")
        try:
            body = response.json()
        except ValueError:
            body = None
        if not isinstance(body, dict) or not str(body.get("userId", "")).startswith("U"):
            raise PermanentError(f"{PRODUCT} did not say which account this is")
        return body

    async def token_account(self, fields: Mapping[str, str]) -> TokenGrant:
        token = SecretStr(fields["token"].strip())
        bot = await self._bot(token)
        basic = str(bot.get("basicId") or "")
        name = str(bot.get("displayName") or basic or "LINE Official Account")
        return TokenGrant(AccountChoice(str(bot["userId"]), name[:200], basic), token)

    async def verify_connection(self, account: Account) -> Health:
        try:
            bot = await self._bot(account.access_token)
        except (AuthExpiredError, PermanentError, TransientError, RateLimitedError) as exc:
            return Health(False, str(exc)[:300])
        if bot["userId"] != account.account_ref:
            return Health(False, "the token now belongs to another account")
        return Health(True, f"{PRODUCT} answered for {bot.get('displayName')}")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        raise PermanentError(f"{PRODUCT} reports no numbers here yet")

    def _text(self, action: ApprovedAction) -> str:
        payload = action.payload
        fmt = str(payload.get("format", ""))
        if fmt != "post":
            raise PermanentError(f"{PRODUCT} does not publish {fmt or 'this format'} by API")
        if payload.get("media"):
            raise PermanentError(
                f"messages to {PRODUCT} made here carry text only for now; add pictures by hand"
            )
        copy = payload.get("copy")
        text = copy.get("text") if isinstance(copy, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise PermanentError("nothing to publish: the text is empty")
        if utf16_length(text) > MAX_TEXT:
            raise PermanentError(f"{PRODUCT} takes at most {MAX_TEXT} characters")
        return text

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        if action.action_type not in ACTIONS:
            raise PermanentError(f"{PRODUCT} does not support {action.action_type}")
        text = self._text(action)
        response = await self._request(
            "POST",
            "/v2/bot/message/broadcast",
            account.access_token,
            "broadcast",
            headers={"X-Line-Retry-Key": retry_key(account, action)},
            body={"messages": [{"type": "text", "text": text}]},
        )
        if response.status_code == 409:
            # Already accepted with our retry key: the first request's id.
            accepted = response.headers.get("x-line-accepted-request-id")
            if accepted:
                raw = json.dumps({"accepted": accepted, "again": True}).encode()
                return ExecutionResult("succeeded", accepted, raw)
        _raise_for(response, "broadcast")
        request_id = response.headers.get("x-line-request-id")
        if not request_id:
            return ExecutionResult("unknown", None, b"", "no request id in the answer")
        return ExecutionResult(
            "succeeded", request_id, json.dumps({"accepted": request_id}).encode()
        )

    async def read_post(self, account: Account, platform_ref: str) -> PostRead:
        raise PermanentError(f"{PRODUCT} can't read a broadcast back")

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        if result.status != "succeeded" or result.platform_ref is None:
            return Verification(False, f"execution {result.status}")
        if json.loads(result.raw).get("accepted") != result.platform_ref:
            return Verification(False, f"{PRODUCT} did not confirm the broadcast")
        return Verification(True, f"{PRODUCT} accepted the broadcast ({result.platform_ref})")

    async def find_published(
        self, account: Account, action: ApprovedAction
    ) -> ExecutionResult | None:
        # Broadcasts can't be searched, but LINE keeps our retry key for 24 hours: sending
        # again answers 409 with the first request (resend="same_key").
        return None
