# Telegram (channel bot)

Platform key `telegram`, channel `telegram`, live realm only. Text posts in the business's
own Telegram channel, through the business's own bot. Connected by pasting the bot token
(from @BotFather, `/newbot`) and the channel's @username or id (`TokenSignIn`); the bot
must be a channel administrator with "post messages". No review needed. The account
reference is the channel id (`-100…`); only the bot token is sealed.

## Docs read on 2026-12-20

From https://core.telegram.org (allowed in this environment's network on 2026-12-20 to
read them), cross-checked with Telegram's own server source
https://github.com/tdlib/telegram-bot-api (commit `5df614c`).

- Bot API https://core.telegram.org/bots/api: requests go to
  `https://api.telegram.org/bot<token>/METHOD` (GET or POST, JSON accepted); answers are
  `{ok, result}` or `{ok: false, description, error_code, parameters}` with
  `ResponseParameters.retry_after` on flood control. Methods used: `getMe`, `getChat`
  (`ChatFullInfo` id, type "channel", title, username), `getChatMember` (status
  "administrator", `can_post_messages`), `sendMessage` (`chat_id` id or @username, `text`
  "1-4096 characters after entities parsing"; returns the Message), `editMessageText`
  (returns the edited Message), `deleteMessage` ("A message can only be deleted if it was
  sent less than 48 hours ago", "Bots granted can_post_messages permissions can delete
  outgoing messages in channels"; returns True).
- FAQ https://core.telegram.org/bots/faq: "In a single chat, avoid sending more than one
  message per second", about 30 messages a second in all, 429 when over.
- BotFather https://core.telegram.org/bots/features#botfather.

## What it does

- `content.publish`, `content.edit_published`, `content.delete`: text only, at most 4,096
  characters, sent exactly as written (no `parse_mode`).
- Verified by Telegram's own answer: the Message it made or edited, in this channel, with
  the text (`read_back=False`: the Bot API has no way to read a channel message by id).
  The link is `t.me/<username>/<id>`, or `t.me/c/<id>/<id>` for a private channel.
- No idempotency key and no search, so a lost answer is never sent again
  (`resend="never"`): a person checks the channel.
- The token is in every request's path: network errors are raised again without the
  request, so it never reaches logs.
- Errors: 401 or 403 (bot removed) mean reconnect; 429 waits `retry_after`; 5xx transient;
  400 permanent with Telegram's description.

Not built: pictures, numbers, replies, deletes after 48 hours. The twin in `twin.py` is for
tests only.
