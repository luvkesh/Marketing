"""Telegram channel connector (``telegram``): text posts in the business's own channel
through its own bot. See README.md for the official pages it was built from.

Connected by pasting the bot's token (from @BotFather) and the channel's @username or id:
the bot must be an administrator of the channel allowed to post. The account reference is
the channel's id; only the bot token is sealed.

The token is part of every request's path, so it is never logged: network errors are
re-raised without the request. A bot can't read a channel's messages, so the send's own
answer (the Message Telegram made) is the verification (``read_back=False``). Telegram
takes no idempotency key and can't be searched, so a lost answer is never sent again
(``resend="never"``).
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

PLATFORM = "telegram"
CHANNEL = "telegram"
PRODUCT = "Telegram"
BASE_URL = "https://api.telegram.org"
DOCS = (
    "https://core.telegram.org/bots/api",
    "https://core.telegram.org/bots/faq",
    "https://core.telegram.org/bots/features#botfather",
)
ACTIONS = ("content.publish", "content.edit_published", "content.delete")
MAX_TEXT = 4096
RETRY_SECONDS = 30.0
BOT_TOKEN_PATTERN = r"[0-9]{5,15}:[A-Za-z0-9_-]{30,50}"  # noqa: S105 - a shape, not one
CHANNEL_PATTERN = r"@?[A-Za-z][A-Za-z0-9_]{3,31}|-100[0-9]{5,15}"
CHAT_ID = re.compile(r"-100[0-9]{5,15}")


def _channel(value: str) -> str:
    value = value.strip().removeprefix("https://t.me/").removeprefix("t.me/")
    if CHAT_ID.fullmatch(value):
        return value
    return "@" + value.removeprefix("@")


def _answer(response: httpx.Response, what: str) -> object:
    """The ``result`` of a Bot API answer, or the contract's error for it."""
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        if response.status_code >= 500:
            raise TransientError(f"{PRODUCT} is unavailable ({what}: {response.status_code})")
        raise PermanentError(f"{PRODUCT} answered something unreadable ({what})")
    if body.get("ok") is True:
        return body.get("result")
    code = response.status_code
    description = str(body.get("description") or "")[:200]
    if code == 401:
        raise AuthExpiredError(f"{PRODUCT} no longer accepts this bot token ({what})")
    if code == 403:
        raise AuthExpiredError(f"the bot can't post in the channel any more ({description})")
    if code == 429:
        parameters = body.get("parameters")
        wait = parameters.get("retry_after") if isinstance(parameters, dict) else None
        raise RateLimitedError(float(wait) if isinstance(wait, int | float) else RETRY_SECONDS)
    if code >= 500:
        raise TransientError(f"{PRODUCT} is unavailable ({what}: {code})")
    raise PermanentError(f"{PRODUCT} refused it ({what}): {description}".rstrip(": "))


def _message(result: object) -> tuple[str, dict[str, object]]:
    if not isinstance(result, dict) or not isinstance(result.get("message_id"), int):
        raise PermanentError(f"{PRODUCT} did not return the message")
    chat = result.get("chat")
    return str(result["message_id"]), chat if isinstance(chat, dict) else {}


def post_url(chat: Mapping[str, object], message_id: str) -> str:
    """t.me/<username>/<id> for a public channel, t.me/c/<id>/<id> for a private one."""
    username = chat.get("username")
    if isinstance(username, str) and username:
        return f"https://t.me/{username}/{message_id}"
    return f"https://t.me/c/{str(chat.get('id', '')).removeprefix('-100')}/{message_id}"


class TelegramConnector:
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
        # FAQ: "In a single chat, avoid sending more than one message per second."
        rate_limit=BucketSpec(capacity=5, refill_per_second=0.5),
        publishing=Publishing(
            formats=(PublishFormat("post", "api"),),
            edits=True,
            deletes=True,
            verified_by="the Message sendMessage and editMessageText return",
            resend="never",
            read_back=False,
        ),
        token_sign_in=TokenSignIn(
            fields=(
                TokenField(
                    "channel",
                    "Your channel",
                    "Its @username, such as @yourbrand, or its id for a private channel.",
                    secret=False,
                    pattern=rf"(https://)?(t\.me/)?({CHANNEL_PATTERN})",
                ),
                TokenField(
                    "bot_token",
                    "Bot token",
                    "Message @BotFather in Telegram, send /newbot and copy the token. Then add "
                    "the bot to your channel as an administrator allowed to post messages.",
                    pattern=BOT_TOKEN_PATTERN,
                ),
            ),
            how_to="https://core.telegram.org/bots/features#botfather",
        ),
    )

    def __init__(self, http: httpx.AsyncClient | None = None, base_url: str = BASE_URL) -> None:
        self._http = http or httpx.AsyncClient(timeout=20.0, follow_redirects=False)
        self._base = base_url.rstrip("/")

    async def _call(
        self, token: SecretStr | None, method: str, what: str, **params: object
    ) -> object:
        if token is None:
            raise AuthExpiredError(f"no {PRODUCT} bot token was given for this call")
        url = f"{self._base}/bot{token.get_secret_value()}/{method}"
        try:
            response = await self._http.post(url, json=params)
        except httpx.HTTPError:
            # The exception carries the request, whose path holds the token: drop it.
            raise TransientError(f"{PRODUCT} did not answer ({what})") from None
        return _answer(response, what)

    async def _check(
        self, token: SecretStr | None, channel: str | int
    ) -> tuple[dict[str, object], dict[str, object]]:
        """The bot and the channel, once the bot is an administrator allowed to post."""
        bot = await self._call(token, "getMe", "check the bot token")
        if not isinstance(bot, dict) or not isinstance(bot.get("id"), int):
            raise PermanentError(f"{PRODUCT} did not say which bot this is")
        chat = await self._call(token, "getChat", "find the channel", chat_id=channel)
        if not isinstance(chat, dict) or not isinstance(chat.get("id"), int):
            raise PermanentError(f"{PRODUCT} did not find the channel")
        if chat.get("type") != "channel":
            raise PermanentError("this is a group or a chat, not a channel")
        member = await self._call(
            token, "getChatMember", "check the bot's rights", chat_id=chat["id"], user_id=bot["id"]
        )
        if not (
            isinstance(member, dict)
            and member.get("status") == "administrator"
            and member.get("can_post_messages") is True
        ):
            raise PermanentError(
                "add the bot to the channel as an administrator allowed to post messages"
            )
        return bot, chat

    async def token_account(self, fields: Mapping[str, str]) -> TokenGrant:
        token = SecretStr(fields["bot_token"].strip())
        bot, chat = await self._check(token, _channel(fields["channel"]))
        username = chat.get("username")
        shown = f"@{username}" if username else str(chat.get("title") or chat["id"])
        return TokenGrant(
            AccountChoice(str(chat["id"]), shown[:200], f"posts as @{bot.get('username', 'bot')}"),
            token,
        )

    @staticmethod
    def _chat_id(account: Account) -> int:
        if not CHAT_ID.fullmatch(account.account_ref):
            raise PermanentError("this is not a Telegram channel reference")
        return int(account.account_ref)

    async def verify_connection(self, account: Account) -> Health:
        try:
            await self._check(account.access_token, self._chat_id(account))
        except (AuthExpiredError, PermanentError, TransientError, RateLimitedError) as exc:
            return Health(False, str(exc)[:300])
        return Health(True, f"the bot can post in the {PRODUCT} channel")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        raise PermanentError(f"{PRODUCT} reports no numbers here yet")

    def _text(self, action: ApprovedAction) -> str:
        payload = action.payload
        if action.action_type == "content.publish":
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
        chat_id = self._chat_id(account)
        token = account.access_token
        if action.action_type == "content.publish":
            # No parse_mode: the text goes out exactly as written.
            result = await self._call(
                token, "sendMessage", "post", chat_id=chat_id, text=self._text(action)
            )
            ref, _ = _message(result)
            return ExecutionResult("succeeded", ref, json.dumps(result).encode())
        ref = str(action.payload.get("platform_ref") or "")
        if not ref.isdigit():
            raise PermanentError("no message to change")
        if action.action_type == "content.delete":
            # Telegram deletes only messages sent less than 48 hours ago.
            result = await self._call(
                token, "deleteMessage", "delete the message", chat_id=chat_id, message_id=int(ref)
            )
            return ExecutionResult("succeeded", ref, json.dumps({"deleted": result}).encode())
        result = await self._call(
            token,
            "editMessageText",
            "edit the message",
            chat_id=chat_id,
            message_id=int(ref),
            text=self._text(action),
        )
        _message(result)
        return ExecutionResult("succeeded", ref, json.dumps(result).encode())

    async def read_post(self, account: Account, platform_ref: str) -> PostRead:
        raise PermanentError(f"a {PRODUCT} bot can't read a channel's messages")

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        if result.status != "succeeded" or result.platform_ref is None:
            return Verification(False, f"execution {result.status}")
        answer = json.loads(result.raw)
        if action.action_type == "content.delete":
            if answer.get("deleted") is True:
                return Verification(True, f"{PRODUCT} said the message was deleted")
            return Verification(False, f"{PRODUCT} did not confirm the delete")
        ref, chat = _message(answer)
        if ref != result.platform_ref or str(chat.get("id")) != account.account_ref:
            return Verification(False, "the message is not in this channel")
        # Telegram trims the ends of a message's text.
        if str(answer.get("text", "")).strip() != self._text(action).strip():
            return Verification(False, "the message does not show the text")
        return Verification(True, f"{PRODUCT} returned the message it made", post_url(chat, ref))

    async def find_published(
        self, account: Account, action: ApprovedAction
    ) -> ExecutionResult | None:
        # No key and no search: after a lost answer the engine never sends again
        # (resend="never"); a person checks the channel.
        return ExecutionResult(
            "unknown", None, b"", f"{PRODUCT} can't be searched: check the channel for the post"
        )
