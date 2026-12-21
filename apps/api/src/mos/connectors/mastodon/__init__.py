"""Mastodon publishing connector (``mastodon``): text posts on the business's own account,
on any Mastodon server. See README.md for the official pages it was built from.

Connected with a pasted access token (``TokenSignIn``): the person makes an application in
their server's settings with the scopes ``read``, ``write:statuses`` and ``write:media``
and pastes the server's name and the token. The account reference is
``<server>:<account id>``; the token is sealed in the vault and handed to the connector for
one call at a time. Every call goes to the server only if it is a public host
(``mos.connectors.public_host``).

Mastodon takes our idempotency key (``Idempotency-Key``, kept for up to an hour), so a send
repeated after a lost answer returns the first post instead of making a second one
(``resend="same_key"``).
"""

import hashlib
import json
from collections.abc import Mapping
from datetime import date

import httpx
from pydantic import SecretStr

from mos.connectors.public_host import HOST, PublicHost, host_name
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

PLATFORM = "mastodon"
CHANNEL = "mastodon"
PRODUCT = "Mastodon"
DOCS = (
    "https://docs.joinmastodon.org/methods/statuses/",
    "https://docs.joinmastodon.org/methods/accounts/#verify_credentials",
    "https://docs.joinmastodon.org/api/rate-limits/",
    "https://docs.joinmastodon.org/api/oauth-scopes/",
    "https://docs.joinmastodon.org/entities/Instance/",
    "https://docs.joinmastodon.org/client/token/",
)
ACTIONS = ("content.publish", "content.delete")
MAX_TEXT = 500
RETRY_SECONDS = 60.0
TOKEN_PATTERN = r"[A-Za-z0-9_\-]{20,200}"  # noqa: S105 - the shape of a token, not one


def _raise_for(response: httpx.Response, what: str) -> None:
    status = response.status_code
    if 200 <= status < 300:
        return
    if status == 401:
        raise AuthExpiredError(f"{PRODUCT} no longer accepts this token ({what})")
    if status == 429:
        raise RateLimitedError(RETRY_SECONDS)
    if status >= 500:
        raise TransientError(f"{PRODUCT} is unavailable ({what}: {status})")
    if status == 403:
        raise PermanentError(
            f"{PRODUCT} refused it ({what}): the token lacks a scope; make one with read, "
            "write:statuses and write:media"
        )
    raise PermanentError(f"{PRODUCT} refused the request ({what}: {status})")


def _json(response: httpx.Response, what: str) -> dict[str, object]:
    try:
        body = response.json()
    except ValueError:
        raise PermanentError(f"{PRODUCT} answered something unreadable ({what})") from None
    if not isinstance(body, dict):
        raise PermanentError(f"{PRODUCT} answered something unreadable ({what})")
    return body


def split_ref(account_ref: str) -> tuple[str, str]:
    """``<server>:<account id>`` as its two parts."""
    host, sep, account_id = account_ref.rpartition(":")
    if not sep or not account_id.isdigit():
        raise PermanentError("this is not a Mastodon account reference")
    return host_name(host), account_id


def idempotency_key(account: Account, action: ApprovedAction) -> str:
    """The same publication sent again from the same account carries the same key."""
    made_for = action.payload.get("publication_id") or action.idempotency_key
    digest = hashlib.sha256(f"{account.account_ref}|{made_for}".encode()).hexdigest()
    return f"mos-{digest[:48]}"


class MastodonConnector:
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
        # "All endpoints and methods can be called 300 times within 5 minutes" per account;
        # deleting is 30 in 30 minutes. A smaller bucket keeps well inside both.
        rate_limit=BucketSpec(capacity=30, refill_per_second=0.5),
        publishing=Publishing(
            formats=(PublishFormat("post", "api"),),
            edits=False,
            deletes=True,
            verified_by="reads the status back with GET /api/v1/statuses/:id",
            resend="same_key",
        ),
        token_sign_in=TokenSignIn(
            fields=(
                TokenField(
                    "server",
                    "Your Mastodon server",
                    "The address you sign in at, such as mastodon.social.",
                    secret=False,
                    pattern=rf"(https://)?{HOST}/?",
                ),
                TokenField(
                    "token",
                    "Access token",
                    "Preferences, Development, New application with read, write:statuses "
                    "and write:media; then open it and copy Your access token.",
                    pattern=TOKEN_PATTERN,
                ),
            ),
            how_to="https://docs.joinmastodon.org/client/token/",
        ),
    )

    def __init__(self, host: PublicHost | None = None) -> None:
        self._host = host or PublicHost()

    def _auth(self, token: SecretStr | None) -> dict[str, str]:
        if token is None:
            raise AuthExpiredError(f"no {PRODUCT} token was given for this call")
        return {"Authorization": f"Bearer {token.get_secret_value()}"}

    async def _me(self, host: str, token: SecretStr | None) -> dict[str, object]:
        response = await self._host.request(
            "GET", host, "/api/v1/accounts/verify_credentials", headers=self._auth(token)
        )
        _raise_for(response, "check the token")
        return _json(response, "check the token")

    async def token_account(self, fields: Mapping[str, str]) -> TokenGrant:
        host = host_name(fields["server"])
        token = SecretStr(fields["token"])
        me = await self._me(host, token)
        account_id, acct = str(me.get("id", "")), str(me.get("acct") or me.get("username") or "")
        if not account_id.isdigit() or not acct:
            raise PermanentError(f"{PRODUCT} did not say whose token this is")
        name = str(me.get("display_name") or "")
        return TokenGrant(
            AccountChoice(f"{host}:{account_id}", f"@{acct}@{host}", name[:200]), token
        )

    async def verify_connection(self, account: Account) -> Health:
        try:
            host, account_id = split_ref(account.account_ref)
            me = await self._me(host, account.access_token)
        except (AuthExpiredError, PermanentError, TransientError, RateLimitedError) as exc:
            return Health(False, str(exc)[:300])
        if str(me.get("id")) != account_id:
            return Health(False, "the token now belongs to another account")
        return Health(True, f"{PRODUCT} answered for @{me.get('acct')}")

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
        if len(text) > MAX_TEXT:
            raise PermanentError(f"{PRODUCT} takes at most {MAX_TEXT} characters by default")
        return text

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        if action.action_type not in ACTIONS:
            raise PermanentError(f"{PRODUCT} does not support {action.action_type}")
        host, _ = split_ref(account.account_ref)
        headers = self._auth(account.access_token)
        if action.action_type == "content.delete":
            ref = str(action.payload.get("platform_ref") or "")
            if not ref.isdigit():
                raise PermanentError("no post to delete")
            response = await self._host.request(
                "DELETE", host, f"/api/v1/statuses/{ref}", headers=headers
            )
            if response.status_code == 404:
                return ExecutionResult("succeeded", ref, b'{"status":"already gone"}')
            _raise_for(response, "delete the post")
            return ExecutionResult("succeeded", ref, response.content)
        text = self._text(action)
        response = await self._host.request(
            "POST",
            host,
            "/api/v1/statuses",
            headers={**headers, "Idempotency-Key": idempotency_key(account, action)},
            data={"status": text, "visibility": "public"},
        )
        if response.status_code == 422:
            reason = str(_json(response, "post").get("error", ""))[:200]
            raise PermanentError(f"{PRODUCT} refused the post: {reason}")
        _raise_for(response, "post")
        body = _json(response, "post")
        ref = str(body.get("id", ""))
        if not ref.isdigit():
            return ExecutionResult("unknown", None, response.content, "no post id in the answer")
        return ExecutionResult("succeeded", ref, response.content)

    async def read_post(self, account: Account, platform_ref: str) -> PostRead:
        host, _ = split_ref(account.account_ref)
        response = await self._host.request(
            "GET",
            host,
            f"/api/v1/statuses/{platform_ref}",
            headers=self._auth(account.access_token),
        )
        if response.status_code == 404:
            return PostRead(platform_ref, None, False, response.content)
        _raise_for(response, "read the post")
        body = _json(response, "read the post")
        url = body.get("url")
        return PostRead(platform_ref, str(url) if url else None, True, response.content)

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
        _, account_id = split_ref(account.account_ref)
        owner = json.loads(read.raw).get("account", {}).get("id")
        if str(owner) != account_id:
            return Verification(False, "the post belongs to another account")
        return Verification(True, f"read back from {PRODUCT}", read.url)

    async def find_published(
        self, account: Account, action: ApprovedAction
    ) -> ExecutionResult | None:
        # Mastodon cannot be searched for what a send made, but it takes our idempotency key:
        # sending again within the hour returns the first post (resend="same_key").
        return None
