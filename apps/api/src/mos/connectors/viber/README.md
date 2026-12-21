# Viber (channel)

Platform key `viber`, channel `viber`, live realm only. Text posts in the business's own
Viber Channel. Connected by pasting the channel's token (channel info, Developer Tools;
only a super admin sees it). The account reference is the channel id (`pa:…`); only the
token is sealed. No review needed.

## Docs read on 2026-12-20

From developers.viber.com (allowed in this environment's network on 2026-12-20):

- Channels Post API https://developers.viber.com/docs/tools/channels-post-api/: only
  channel super admins get a token; "To send messages using this API, it is necessary to
  set a webhook" (`POST https://chatapi.viber.com/pa/set_webhook` `{url, auth_token}`, an
  HTTPS URL with a trusted certificate that answers 200 to Viber's check); posting does not
  call the webhook. `get_account_info` gives `Id`, `chat_hostname` and `members` (role
  `superadmin` or `admin`; "Only the superadmins' ID should be used as the sender ID").
  `POST /pa/post` `{auth_token, from, type: "text", text}`, text "Max 7000 characters".
  Status codes: 0 ok, 1 invalidUrl, 2 invalidAuthToken, 3 badData, 4 missingData, 7
  publicAccountBlocked, 8 publicAccountNotFound, 9 publicAccountSuspended, 10
  webhookNotSet, 12 tooManyRequests. A new token only by email to Viber's support.
- REST Bot API https://developers.viber.com/docs/api/rest-bot-api/: the answer to a send
  is `{status, status_message, message_token, ...}`.

## What it does

- `content.publish` only: Viber has no edit, delete or read of channel posts. Text only, at
  most 7,000 characters. Each post reads the channel (the super admin to post as), sets the
  webhook to `MOS_WEB_URL/hooks/viber` (the web app's route answers 200 and reads nothing),
  then posts. Everything happens inside the approved post, behind the Action Gateway.
- Verified by Viber's answer: status 0 and the message token (`read_back=False`).
- No idempotency key and no search: never sent again after a lost answer
  (`resend="never"`).
- Errors: status 2 or 8 means reconnect; 12 waits a minute; 7 or 9 permanent (the channel
  is blocked or suspended); 5xx transient. The token is in the body; network errors are
  raised without the request.

Not built: pictures (JPEG only, 1 MB), numbers, replies. The twin in `twin.py` is for tests.
