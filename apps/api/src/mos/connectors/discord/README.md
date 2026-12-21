# Discord (channel webhook)

Platform key `discord`, channel `discord`, live realm only. Posts text in one channel of the
business's Discord server through a webhook the server's admin makes (Server Settings,
Integrations, Webhooks, New Webhook, Copy Webhook URL). Connected by pasting that link
(`TokenSignIn`); no bot, no app review. The account reference is `<guild id>:<webhook id>`,
and only the webhook token is sealed in the vault.

## Docs read on 2026-12-20

From the official repository https://github.com/discord/discord-api-docs (commit `f97af66`,
2026-12-18), published at https://discord.com/developers/docs.

- Intro to webhooks: https://support.discord.com/hc/en-us/articles/228383668
- Get Webhook with Token `GET /webhooks/{id}/{token}`, Execute Webhook
  `POST /webhooks/{id}/{token}?wait=true`, Get/Edit/Delete Webhook Message
  `/webhooks/{id}/{token}/messages/{message id}`:
  https://discord.com/developers/docs/resources/webhook (`content` up to 2000 characters;
  `wait=true` returns the message; Discord advises `allowed_mentions` for text we did not
  type ourselves; an edit without `allowed_mentions` parses mentions again).
- Allowed mentions: https://discord.com/developers/docs/resources/message#allowed-mentions-object
  (`{"parse": []}` pings nobody).
- Error code 10008 "Unknown message": https://discord.com/developers/docs/topics/opcodes-and-status-codes
- Rate limits (429 with `retry_after` in seconds): https://discord.com/developers/docs/topics/rate-limits
- API v10 base `https://discord.com/api/v10`: https://discord.com/developers/docs/reference

## What it does

- `content.publish`, `content.edit`, `content.delete`: text only, at most 2000 characters,
  always with `allowed_mentions {"parse": []}` so a post never pings `@everyone`.
- Verified by reading the message back through the webhook. The post's link is
  `https://discord.com/channels/{guild}/{channel}/{message}`.
- Webhooks take no idempotency key and can't be searched, so after a lost answer the
  engine never sends again (`resend="never"`): `find_published` answers "unknown" and a
  person checks the channel.
- Errors: a deleted webhook (404 that isn't 10008) or 401 means reconnect; 429 waits for
  `retry_after`; 5xx transient.

Not built: pictures, numbers, replies (a webhook can't read the channel). The twin in
`twin.py` is a mock HTTP server for tests only.
