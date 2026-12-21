"""Discord publishing connector (``discord``): text posts to one channel of the business's
Discord server through a channel webhook. See README.md for the official pages it was built
from.

Connected with a pasted webhook link (``TokenSignIn``): Server Settings, Integrations,
Webhooks, New Webhook, Copy Webhook URL. The account reference is
``<guild id>:<webhook id>``; the webhook's token (the last part of the link) is sealed in the
vault and handed to the connector for one call at a time. Posts never mention anyone
(``allowed_mentions`` is empty), so an AI-written post cannot ping @everyone.

A webhook can neither be searched nor take an idempotency key, so after a send whose answer
was lost the engine never sends again (``resend="never"``): ``find_published`` says the
outcome is unknown and a person checks the channel.
"""

import json
import re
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

PLATFORM = "discord"
CHANNEL = "discord"
PRODUCT = "Discord"
BASE_URL = "https://discord.com/api/v10"
DOCS = (
    "https://discord.com/developers/docs/resources/webhook",
    "https://discord.com/developers/docs/resources/message#allowed-mentions-object",
    "https://discord.com/developers/docs/topics/rate-limits",
    "https://discord.com/developers/docs/reference",
    "https://discord.com/developers/docs/topics/opcodes-and-status-codes#json",
    "https://support.discord.com/hc/en-us/articles/228383668",
)
ACTIONS = ("content.publish", "content.edit_published", "content.delete")
MAX_TEXT = 2000
RETRY_SECONDS = 5.0
SNOWFLAKE = r"\d{15,25}"
WEBHOOK = (
    rf"https://(?:discord\.com|discordapp\.com|canary\.discord\.com|ptb\.discord\.com)"
    rf"/api(?:/v\d+)?/webhooks/({SNOWFLAKE})/([A-Za-z0-9_\-]{{30,120}})/?"
)
NO_MENTIONS: dict[str, list[str]] = {"parse": []}


def _retry_after(response: httpx.Response) -> float:
    try:
        return float(response.json().get("retry_after", RETRY_SECONDS))
    except (ValueError, AttributeError, TypeError):
        header = response.headers.get("Retry-After", "")
        try:
            return float(header)
        except ValueError:
            return RETRY_SECONDS


def _raise_for(response: httpx.Response, what: str) -> None:
    status = response.status_code
    if 200 <= status < 300:
        return
    if status in (401, 404):
        # A deleted webhook answers 404 ("Unknown Webhook"); its token no longer works.
        raise AuthExpiredError(f"{PRODUCT} no longer knows this webhook ({what})")
    if status == 429:
        raise RateLimitedError(_retry_after(response))
    if status >= 500:
        raise TransientError(f"{PRODUCT} is unavailable ({what}: {status})")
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
    """``<guild id>:<webhook id>`` as its two parts."""
    guild, sep, webhook = account_ref.partition(":")
    if (
        not sep
        or re.fullmatch(SNOWFLAKE, guild) is None
        or re.fullmatch(SNOWFLAKE, webhook) is None
    ):
        raise PermanentError("this is not a Discord webhook reference")
    return guild, webhook


class DiscordWebhookConnector:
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
        # Discord sends its limits in headers and says not to hard-code them; a 429 carries
        # retry_after. A small bucket per webhook keeps clear of them.
        rate_limit=BucketSpec(capacity=5, refill_per_second=0.5),
        publishing=Publishing(
            formats=(PublishFormat("post", "api"),),
            edits=True,
            deletes=True,
            verified_by="reads the message back with Get Webhook Message",
            resend="never",
        ),
        token_sign_in=TokenSignIn(
            fields=(
                TokenField(
                    "webhook",
                    "Webhook link",
                    "Server Settings, Integrations, Webhooks, New Webhook: pick the channel, "
                    "then Copy Webhook URL.",
                    pattern=WEBHOOK,
                ),
            ),
            how_to="https://support.discord.com/hc/en-us/articles/228383668",
        ),
    )

    def __init__(self, http: httpx.AsyncClient | None = None, base_url: str = BASE_URL) -> None:
        self._http = http or httpx.AsyncClient(timeout=20.0, follow_redirects=False)
        self._base = base_url.rstrip("/")

    def _url(self, webhook: str, token: SecretStr | None, tail: str = "") -> str:
        if token is None:
            raise AuthExpiredError(f"no {PRODUCT} webhook token was given for this call")
        return f"{self._base}/webhooks/{webhook}/{token.get_secret_value()}{tail}"

    async def _call(
        self,
        method: str,
        url: str,
        what: str,
        *,
        params: Mapping[str, str] | None = None,
        body: Mapping[str, object] | None = None,
    ) -> httpx.Response:
        try:
            return await self._http.request(method, url, params=params, json=body)
        except httpx.TransportError as exc:
            raise TransientError(f"{PRODUCT} could not be reached ({what})") from exc

    async def _webhook(self, webhook: str, token: SecretStr | None) -> dict[str, object]:
        response = await self._call("GET", self._url(webhook, token), "check the webhook")
        _raise_for(response, "check the webhook")
        return _json(response, "check the webhook")

    async def token_account(self, fields: Mapping[str, str]) -> TokenGrant:
        found = re.fullmatch(WEBHOOK, fields["webhook"].strip())
        if found is None:
            raise PermanentError("paste the whole webhook link Discord copied")
        webhook, token = found.group(1), SecretStr(found.group(2))
        about = await self._webhook(webhook, token)
        guild, channel = str(about.get("guild_id") or ""), str(about.get("channel_id") or "")
        if re.fullmatch(SNOWFLAKE, guild) is None or str(about.get("id")) != webhook:
            raise PermanentError("this webhook does not post to a server channel")
        name = str(about.get("name") or "Discord webhook")
        return TokenGrant(
            AccountChoice(f"{guild}:{webhook}", name[:200], f"channel {channel}"), token
        )

    async def verify_connection(self, account: Account) -> Health:
        try:
            _, webhook = split_ref(account.account_ref)
            about = await self._webhook(webhook, account.access_token)
        except (AuthExpiredError, PermanentError, TransientError, RateLimitedError) as exc:
            return Health(False, str(exc)[:300])
        return Health(True, f"{PRODUCT} answered for webhook {about.get('name')}")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        raise PermanentError(f"{PRODUCT} webhooks report no numbers")

    def _text(self, action: ApprovedAction) -> str:
        payload = action.payload
        if action.action_type == "content.publish":
            fmt = str(payload.get("format", ""))
            if fmt != "post":
                raise PermanentError(f"{PRODUCT} does not publish {fmt or 'this format'} by API")
            if payload.get("media"):
                raise PermanentError(
                    f"posts to {PRODUCT} made here carry text only for now; add files by hand"
                )
        copy = payload.get("copy")
        text = copy.get("text") if isinstance(copy, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise PermanentError("nothing to post: the text is empty")
        if len(text) > MAX_TEXT:
            raise PermanentError(f"{PRODUCT} takes at most {MAX_TEXT} characters")
        return text

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        if action.action_type not in ACTIONS:
            raise PermanentError(f"{PRODUCT} does not support {action.action_type}")
        _, webhook = split_ref(account.account_ref)
        token = account.access_token
        if action.action_type == "content.publish":
            text = self._text(action)
            response = await self._call(
                "POST",
                self._url(webhook, token),
                "post",
                # wait=true: Discord confirms the message was saved and returns it.
                params={"wait": "true"},
                body={"content": text, "allowed_mentions": NO_MENTIONS},
            )
            _raise_for(response, "post")
            ref = str(_json(response, "post").get("id", ""))
            if re.fullmatch(SNOWFLAKE, ref) is None:
                return ExecutionResult("unknown", None, response.content, "no message id")
            return ExecutionResult("succeeded", ref, response.content)
        ref = str(action.payload.get("platform_ref") or "")
        if re.fullmatch(SNOWFLAKE, ref) is None:
            raise PermanentError("no message to change")
        url = self._url(webhook, token, f"/messages/{ref}")
        if action.action_type == "content.delete":
            response = await self._call("DELETE", url, "delete the message")
            _raise_for(response, "delete the message")
            return ExecutionResult("succeeded", ref, b'{"status":"deleted"}')
        response = await self._call(
            "PATCH",
            url,
            "edit the message",
            body={"content": self._text(action), "allowed_mentions": NO_MENTIONS},
        )
        _raise_for(response, "edit the message")
        return ExecutionResult("succeeded", ref, response.content)

    async def read_post(self, account: Account, platform_ref: str) -> PostRead:
        guild, webhook = split_ref(account.account_ref)
        url = self._url(webhook, account.access_token, f"/messages/{platform_ref}")
        response = await self._call("GET", url, "read the message")
        if response.status_code == 404:
            body = response.content
            # 10008 is Discord's "Unknown Message"; a 404 for the webhook itself is an expired
            # connection, not a missing post.
            try:
                code = json.loads(body).get("code")
            except (ValueError, AttributeError):
                code = None
            if code == 10008:
                return PostRead(platform_ref, None, False, body)
        _raise_for(response, "read the message")
        message = _json(response, "read the message")
        channel = str(message.get("channel_id") or "")
        link = f"https://discord.com/channels/{guild}/{channel}/{platform_ref}" if channel else None
        return PostRead(platform_ref, link, True, response.content)

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        if result.status != "succeeded" or result.platform_ref is None:
            return Verification(False, f"execution {result.status}")
        read = await self.read_post(account, result.platform_ref)
        if action.action_type == "content.delete":
            if read.exists:
                return Verification(False, "the message is still there")
            return Verification(True, f"{PRODUCT} no longer returns the message")
        if not read.exists:
            return Verification(False, f"{PRODUCT} does not return this message")
        if action.action_type == "content.edit_published":
            content = json.loads(read.raw).get("content")
            if content != self._text(action):
                return Verification(False, "the message does not show the new text")
        return Verification(True, f"read back from {PRODUCT}", read.url)

    async def find_published(
        self, account: Account, action: ApprovedAction
    ) -> ExecutionResult | None:
        # A webhook cannot list what it sent and takes no idempotency key: never send again
        # after a lost answer (resend="never"); a person checks the channel.
        return ExecutionResult(
            "unknown",
            None,
            b"",
            "Discord cannot be asked whether the first send arrived; check the channel",
        )
