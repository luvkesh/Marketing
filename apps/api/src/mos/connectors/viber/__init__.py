"""Viber channel connector (``viber``): text posts in the business's own Viber Channel. See
README.md for the official pages it was built from.

Connected by pasting the channel's token (the channel's info screen, Developer Tools; only
a channel super admin has one). The account reference is the channel's id (``pa:…``); only
the token is sealed. Viber posts only for a channel whose webhook is set and answers, so
each post first sets it to this deployment's ``/hooks/viber`` (a web route that answers 200
and reads nothing); setting it again is harmless, and doing it inside the approved post
keeps every change on Viber behind the Action Gateway.

Viber can't edit, delete, read back or search channel posts, and takes no idempotency key:
the post's own answer (status 0 and its message token) is the verification
(``read_back=False``) and a lost answer is never sent again (``resend="never"``).
"""

import json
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

PLATFORM = "viber"
CHANNEL = "viber"
PRODUCT = "Viber"
BASE_URL = "https://chatapi.viber.com/pa"
DOCS = (
    "https://developers.viber.com/docs/tools/channels-post-api/",
    "https://developers.viber.com/docs/api/rest-bot-api/",
)
ACTIONS = ("content.publish",)
MAX_TEXT = 7000
RETRY_SECONDS = 60.0
TOKEN_PATTERN = r"[A-Za-z0-9]{8,40}(-[A-Za-z0-9]{8,40}){1,4}"  # noqa: S105 - a shape, not one
# Viber's status codes (Channels Post API, Error Codes).
INVALID_TOKEN, NOT_FOUND, TOO_MANY = 2, 8, 12
BLOCKED = {7: "blocked", 9: "suspended"}


def webhook_url() -> str:
    from mos.core.config import get_settings

    return f"{get_settings().web_base}/hooks/viber"


def _answer(response: httpx.Response, what: str) -> dict[str, object]:
    if response.status_code >= 500:
        raise TransientError(f"{PRODUCT} is unavailable ({what}: {response.status_code})")
    if response.status_code == 429:
        raise RateLimitedError(RETRY_SECONDS)
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("status"), int):
        raise PermanentError(f"{PRODUCT} answered something unreadable ({what})")
    status = body["status"]
    reason = str(body.get("status_message") or "")[:200]
    if status == 0:
        return body
    if status in {INVALID_TOKEN, NOT_FOUND}:
        raise AuthExpiredError(f"{PRODUCT} no longer accepts this channel token ({what})")
    if status == TOO_MANY:
        raise RateLimitedError(RETRY_SECONDS)
    if status in BLOCKED:
        raise PermanentError(f"{PRODUCT} says the channel is {BLOCKED[status]}")
    raise PermanentError(f"{PRODUCT} refused it ({what}): {status} {reason}".rstrip())


def _super_admin(info: Mapping[str, object]) -> str:
    """The channel super admin posts go out as (get_account_info's ``members``)."""
    members = info.get("members")
    for member in members if isinstance(members, list) else []:
        if isinstance(member, dict) and member.get("role") == "superadmin" and member.get("id"):
            return str(member["id"])
    raise PermanentError("only a channel super admin's token can post: none was found")


class ViberConnector:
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
        # No limit is documented for channel posts (only 500 a 10 s window for bot
        # broadcasts); a post takes three calls, so a small bucket.
        rate_limit=BucketSpec(capacity=6, refill_per_second=0.2),
        publishing=Publishing(
            formats=(PublishFormat("post", "api"),),
            edits=False,
            deletes=False,
            verified_by="the post's answer from /pa/post (status 0 and its message token)",
            resend="never",
            read_back=False,
        ),
        token_sign_in=TokenSignIn(
            fields=(
                TokenField(
                    "token",
                    "Channel token",
                    "In Viber, open your channel's info, scroll to Developer Tools and copy the "
                    "token. Only the channel's super admin sees it.",
                    pattern=TOKEN_PATTERN,
                ),
            ),
            how_to="https://developers.viber.com/docs/tools/channels-post-api/",
        ),
    )

    def __init__(
        self,
        http: httpx.AsyncClient | None = None,
        base_url: str = BASE_URL,
        hook: str | None = None,
    ) -> None:
        self._http = http or httpx.AsyncClient(timeout=20.0, follow_redirects=False)
        self._base = base_url.rstrip("/")
        self._hook = hook

    async def _call(
        self, token: SecretStr | None, method: str, what: str, **body: object
    ) -> dict[str, object]:
        if token is None:
            raise AuthExpiredError(f"no {PRODUCT} channel token was given for this call")
        try:
            response = await self._http.post(
                f"{self._base}/{method}", json={"auth_token": token.get_secret_value(), **body}
            )
        except httpx.HTTPError:
            raise TransientError(f"{PRODUCT} did not answer ({what})") from None
        return _answer(response, what)

    async def _info(self, token: SecretStr | None) -> dict[str, object]:
        info = await self._call(token, "get_account_info", "read the channel")
        if not str(info.get("Id", "")).startswith("pa:"):
            raise PermanentError(f"{PRODUCT} did not say which channel this is")
        return info

    async def token_account(self, fields: Mapping[str, str]) -> TokenGrant:
        token = SecretStr(fields["token"].strip())
        info = await self._info(token)
        _super_admin(info)
        name = str(info.get("chat_hostname") or info.get("name") or "Viber channel")
        return TokenGrant(AccountChoice(str(info["Id"]), name[:200]), token)

    async def verify_connection(self, account: Account) -> Health:
        try:
            info = await self._info(account.access_token)
            _super_admin(info)
        except (AuthExpiredError, PermanentError, TransientError, RateLimitedError) as exc:
            return Health(False, str(exc)[:300])
        if info["Id"] != account.account_ref:
            return Health(False, "the token now belongs to another channel")
        return Health(True, f"{PRODUCT} answered for the channel")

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
            raise PermanentError(f"{PRODUCT} takes at most {MAX_TEXT} characters")
        return text

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        if action.action_type not in ACTIONS:
            raise PermanentError(f"{PRODUCT} does not support {action.action_type}")
        text = self._text(action)
        token = account.access_token
        info = await self._info(token)
        if info["Id"] != account.account_ref:
            raise AuthExpiredError("the token now belongs to another channel")
        sender = _super_admin(info)
        await self._call(token, "set_webhook", "set the webhook", url=self._hook or webhook_url())
        answer = await self._call(token, "post", "post", type="text", text=text, **{"from": sender})
        ref = answer.get("message_token")
        if not isinstance(ref, int):
            return ExecutionResult("unknown", None, json.dumps(answer).encode(), "no token")
        return ExecutionResult("succeeded", str(ref), json.dumps(answer).encode())

    async def read_post(self, account: Account, platform_ref: str) -> PostRead:
        raise PermanentError(f"{PRODUCT} can't read a channel's posts back")

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        if result.status != "succeeded" or result.platform_ref is None:
            return Verification(False, f"execution {result.status}")
        answer = json.loads(result.raw)
        if answer.get("status") != 0 or str(answer.get("message_token")) != result.platform_ref:
            return Verification(False, f"{PRODUCT} did not confirm the post")
        return Verification(True, f"{PRODUCT} accepted the post (message {result.platform_ref})")

    async def find_published(
        self, account: Account, action: ApprovedAction
    ) -> ExecutionResult | None:
        # No key and no search: after a lost answer the engine never sends again
        # (resend="never"); a person checks the channel.
        return ExecutionResult(
            "unknown", None, b"", f"{PRODUCT} can't be searched: check the channel for the post"
        )
