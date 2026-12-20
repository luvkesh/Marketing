# LINE (Official Account broadcast)

Platform key `line`, channel `line`, live realm only. A text message to every friend of the
business's LINE Official Account (Messaging API broadcast). LINE VOOM posts have no API, so
this is how a business "posts" on LINE. Connected by pasting a long-lived channel access
token (LINE Developers Console, the channel's Messaging API tab). The account reference is
the bot's `userId`; only the token is sealed. No review needed.

## Docs read on 2026-12-20

From developers.line.biz (allowed in this environment's network on 2026-12-20; the
reference page renders in the browser, so its source was read from
https://github.com/line/line-developers-docs-source, commit `0576869`) and the official
OpenAPI https://github.com/line/line-openapi (commit `fcbb27a`):

- Send broadcast message `POST https://api.line.me/v2/bot/message/broadcast`
  `{messages: [{type: "text", text}]}` (1 to 5 messages), optional `X-Line-Retry-Key` (a
  UUID we make), rate limit 60 requests per hour; 409 "An API request with the same retry
  key has already been accepted" with `X-Line-Accepted-Request-Id`; success gives
  `X-Line-Request-Id`.
- Retrying an API request: "A retry key is valid for 24 hours after the first request."
- Get bot info `GET /v2/bot/info` (`userId`, `basicId`, `displayName`).
- Text message: "Max character limit: 5000", counted in UTF-16 code units
  (https://developers.line.biz/en/docs/messaging-api/text-character-count/).
- Pricing https://developers.line.biz/en/docs/messaging-api/pricing/: every plan has free
  messages a month; a broadcast counts one per friend reached; past the limit LINE refuses
  (429 "You have reached your monthly limit."); paid additional messages only on plans
  that allow them, up to a maximum the business sets in LINE Official Account Manager.
- Status codes and errors: 401 bad token, 429 rate limit or monthly limit, 400 bad body.

## What it does

- `content.publish`: text only, at most 5,000 UTF-16 code units, to every friend.
  The retry key is a UUIDv5 of the account and the publication, so a resend inside 24 hours
  is answered 409 with the first request id (`resend="same_key"`); the engine retries an
  unknown outcome within minutes.
- Verified by LINE's acceptance (`read_back=False`: a broadcast can't be read back, edited
  or deleted).
- The monthly limit is LINE's own: when it is reached, the post is held with a plain
  reason instead of retried. The app adds no charges of its own; any paid extra messages
  stay within the cap the business sets with LINE.
- Errors: 401 reconnect, 429 waits two minutes (or permanent for the monthly limit), 5xx
  transient. Network errors are raised without the request (the token is in a header).

Not built: pictures, numbers (delivery counts), replies, sending to a part of the friends.
The twin in `twin.py` is for tests only.
