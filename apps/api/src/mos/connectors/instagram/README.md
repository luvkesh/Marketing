# Instagram account insights connector (`instagram`)

Backlog 2.6.5 (Meta insights, read). Reads a brand's Instagram professional account (business
or creator) results with a Meta sign-in: the Instagram API with Facebook Login, so the
account must be linked to a Facebook Page the person works on. Permissions
`instagram_basic`, `instagram_content_publish`, `instagram_manage_insights`, `pages_show_list`,
`pages_read_engagement`.

Resource `trending_audio` (added 2026-12-22, owner: "Use of trending audio and songs are
missing") asks `GET /ig_audio?audio_type=music&user_id=<ig id>` with no search words, which
lists the music trending on Instagram. It needs `instagram_basic` and
`instagram_content_publish`, with Facebook Login only, so `instagram_content_publish` is in the
scopes now: accounts connected before must be reconnected, and the platform's Meta app needs
the permission (App Review for people outside the app's roles). A refusal is kept as
`unavailable` (its code only), so the insights go on syncing. Kept per sound: `audio_id`,
`title`, `display_artist`, `duration_in_ms`, `cover_artwork_thumbnail_uri`,
`on_platform_audio_preview_link`, `is_ads_eligible`, `audio_type`; `download_url` (expires in
about 1.5 days) is never kept: the sound is used inside Instagram only (added when the Reel is
posted, or attached with `audio_configuration` once Reels publishing by API is built), never
mixed into our own file. No observations.
Its accounts fill `meta_insights` measurement sources on channel `instagram`.

## Publishing (read 2026-12-27, Graph API v26.0)

Built 2026-12-27 (owner: "Let's make FB insta truly connectable"). Official pages:
- Content publishing (Facebook Login for Business path: Page access token, `instagram_basic`,
  `instagram_content_publish`, `pages_read_engagement`; `ads_management` and `ads_read` too
  when the person's Page role comes through Business Manager; JPEG only; carousel up to 10
  items; container `status_code` EXPIRED / ERROR / FINISHED / IN_PROGRESS / PUBLISHED, "once
  per minute, for no more than 5 minutes"; 100 API-published posts per moving 24 hours, while
  the carousel section says 50; media must be on a public server; Page Publishing
  Authorization): https://developers.facebook.com/docs/instagram-platform/content-publishing/
- IG Container: https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-container
- IG Media (fields; `owner` "returned only if the app user created the media"; DELETE with
  `instagram_basic` and `instagram_manage_contents`, whole carousels only; captions are not
  editable): https://developers.facebook.com/docs/instagram-platform/reference/instagram-media/
- Media deleting API announced 2025-12-03: https://developers.facebook.com/blog/post/2025/12/03/instragram-api-updates/

What it does, only in the connector worker with an execution token, with the token of the
Page the account is linked to (`GET /me/accounts?fields=access_token,instagram_business_account{id}`):

1. `GET /{ig-user-id}/content_publishing_limit?fields=quota_usage,config`: when the posts
   for the moving 24 hours are used, it waits an hour (rate limited) and makes nothing.
2. A container per item: `POST /{ig-user-id}/media` with `image_url` (JPEG) or
   `video_url` + `media_type=VIDEO`; carousel items with `is_carousel_item=true`, then the
   carousel with `media_type=CAROUSEL` and `children`; a reel `media_type=REELS`; a story
   `media_type=STORIES` (no caption). `caption` is the post's text.
3. `GET /{container-id}?fields=status_code` every 10 seconds for at most 3 minutes (our
   attempt has 5 in all) until FINISHED. ERROR or EXPIRED is a refusal; still processing
   after that, nothing has been published, and the engine reads the account and asks again.
4. `POST /{ig-user-id}/media_publish` with `creation_id`.
5. Verified by reading the media back (`id,permalink,owner,...`): its owner must be the
   account; the post's address is its `permalink`.

Deletes: `DELETE /{ig-media-id}` (needs `instagram_manage_contents`, asked at sign-in).
Captions can't be edited by API, so it has no edits.

- **Files**: Instagram fetches each file from a short-lived (2 hour) link the engine makes
  for the send (`Publishing.fetches_media`). Pictures that are not JPEG are held back by
  QA before (format limits) and refused here too.
- **No double posts**: after a send whose answer was lost the engine reads first: one of the
  account's recent media (`GET /{ig-user-id}/media`) with the same caption from the last
  48 hours is that send's post. A story has no caption to find, so a person looks.
- **Permissions per account**: an account whose sign-in did not grant `instagram_basic`,
  `instagram_content_publish` and `pages_read_engagement` stays "a person posts it", with the
  reason. Accounts connected before must sign in again for deletes
  (`instagram_manage_contents` was added to the scopes).
- **Not done**: resumable uploads for large videos (`upload_type=resumable`), alt text,
  trial reels, user tags, collaborators, `audio_configuration` for trending sounds, and a
  run against a real account.

## Comments (read 2026-12-29, Graph API v26.0)

Sources: [IG Media comments](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-media/comments),
[IG Comment](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-comment),
[IG Comment replies](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-comment/replies).
Code: `mos.connectors.meta_comments`.

- **Read** (`post_comments`, also read every couple of minutes while First Hello is on, and
  at once on a webhook notice): `GET /{ig-user-id}/media?fields=id,timestamp,media_product_type&limit=25`,
  then for each post of the last 30 days (stories skipped)
  `GET /{ig-media-id}/comments?fields=id,text,timestamp,from{id,username},username,replies{…}&limit=50`
  (at most 4 pages). Replies come only through the `replies` expansion. "Comments cannot be
  filtered by timestamp", so a comment is kept when it was written on the window's days.
  The account's own comments are left out. Comments on live videos and on ads are not read.
- **Permissions**: `instagram_basic`, `instagram_manage_comments`, `pages_read_engagement`
  (`username` needs manage_comments since 2024-08-27). `instagram_manage_comments` is asked
  for at sign-in but not required (`oauth_optional_scopes`): until Meta's App Review only
  people with a role on the app can grant it. Without it the read is refused with that
  reason (code 10 or 200–299) and the account is NOT marked expired.
- **Reply** (`community.reply`, through the gateway and the connector worker only):
  `POST /{ig-comment-id}/replies` with `message`, the person's token ("A User access token
  from the user who created the comment"). "You can only reply to top-level comments", so a
  reply to a reply goes to its top-level comment (`parent_ref`). Hidden comments and live
  video comments take no replies. Verified by reading the reply back (same words); a lost
  answer is found among the comment's replies of the last 48 hours with the same words.

## Private messages (read 2026-12-29, Graph API v26.0)

Source: [Conversations API](https://developers.facebook.com/docs/messenger-platform/conversations).
Code: `mos.connectors.meta_messages`. Replies: [Send API reference](https://developers.facebook.com/docs/messenger-platform/reference/send-api),
[Instagram send a message](https://developers.facebook.com/documentation/business-messaging/instagram-messaging/features/send-message),
[Human Agent](https://developers.facebook.com/documentation/development/features-reference/human-agent),
read 2026-12-29.

- **Read** (`messages`, also every couple of minutes while First Hello is on, and at once on a
  webhook notice): with the token of the Page the account is linked to,
  `GET /{page-id}/conversations?platform={instagram|messenger}&fields=id,updated_time,messages.limit(20){id,created_time,from,to,message}&limit=25`,
  newest chats first, until chats older than the window (at most 4 pages). Meta gives
  "details about the 20 most recent messages" only, and chats in Requests inactive for 30
  days are not returned. A message is kept when it was sent on the window's days and not by
  the account itself, as a `community_comment` of channel `instagram_dm` or `messenger`
  (`post_ref` the conversation).
- **Permissions**: Instagram `instagram_basic`, `instagram_manage_messages`,
  `pages_manage_metadata` and the MESSAGING task on the linked Page; Messenger
  `pages_messaging`, `pages_manage_metadata`, `pages_read_engagement`. The messaging ones are
  asked for at sign-in but not required: without them the read says why (Inbox's "can't
  read") and the account stays connected.
- **Unsend**: Instagram's webhook sends `is_deleted`; our copy's words are deleted at once
  (`mos.community.messages.forget_unsent`). Messenger sends no unsend event (accepted by
  the owner, 2026-12-29).
- **Reply** (`community.message_reply`, worker only): `POST /{page-id}/messages` with the
  Page's token, `recipient={"id": <PSID or IGSID>}` (given to the worker for the one call,
  never in the request), `message={"text": ...}` and `messaging_type=RESPONSE` inside the
  24-hour standard window. A person's reply after it and within 7 days of the customer's
  message goes with `messaging_type=MESSAGE_TAG` and `tag=HUMAN_AGENT`; the Human Agent
  feature needs App Review and business verification. `mos.community.replies` decides which
  in code; an agent's reply never carries the tag. Meta answers `recipient_id` and
  `message_id`. Verified by `GET /{message-id}?fields=id,message,from` (sent by this
  account, same words); a lost answer is looked for among the chat's 20 newest messages
  (same words, from this account, last 48 hours). Longest text: Instagram: "1,000 bytes or less, encoded as UTF-8" (counted in bytes).

## Webhooks (read 2026-12-29, Graph API v26.0)

Sources: [Webhooks getting started](https://developers.facebook.com/docs/graph-api/webhooks/getting-started),
[Instagram webhooks](https://developers.facebook.com/docs/instagram-platform/webhooks),
[Messenger webhooks](https://developers.facebook.com/docs/messenger-platform/webhooks),
[Page feed field](https://developers.facebook.com/docs/graph-api/webhooks/reference/page/#feed).

- One address for every account: `GET/POST /api/v1/hooks/meta` (`mos.api.meta_webhook_routes`).
  The set-up check answers `hub.challenge` only when `hub.mode` is `subscribe` and
  `hub.verify_token` equals `MOS_META_WEBHOOK_VERIFY_TOKEN`.
- Every POST must carry `X-Hub-Signature-256`, an HMAC-SHA256 of the body as sent with the
  app secret (`MOS_META_APP_SECRET`); anything else is refused (401) and not read.
- Meta wants a 200 within 5 seconds, retries for about an hour, then turns the subscription
  off; it may send a change twice or out of order. So the route only notes each change
  (`meta_notice`, unique per account and change) and a change the account can read starts a
  read at once through the outbox (`integration.meta_notice`). Nothing a customer wrote is
  kept from the notice: the read fetches it.
- Read: Instagram `comments` (value `id`, `media.id`), Page `feed` with item `comment`
  (`comment_id`, `post_id`, `verb`), and `messaging` entries (`message.mid`; `is_echo` is our
  own send and skipped; `is_deleted` is an unsend, Instagram only; `message_edit`, Messenger
  only). Others are ignored.
- The organization comes from the account the entry names (`mos_meta_accounts`, a narrow
  lookup over connected accounts). An account nobody connected, or one revoked, is answered
  and dropped.
- Not done here: subscribing a Page (`POST /{page-id}/subscribed_apps`, needs
  `pages_manage_metadata`), reading real comments and messages (next PRs). No Meta setting is
  changed by this code.

## Official documentation (read 2026-12-13, Graph API v26.0)

- Audio API (read 2026-12-22: `ig_audio`, its fields, `download_url` expiry, attaching a sound
  with `audio_configuration` on `POST /{ig-user-id}/media`, permissions): https://developers.facebook.com/docs/instagram-platform/content-publishing/audio-api

- Instagram API with Facebook Login (host `graph.facebook.com`, permissions): https://developers.facebook.com/docs/instagram-platform/instagram-api-with-facebook-login
- Insights guide (permissions, "User Metrics data is stored for up to 90 days", empty set
  instead of 0, accounts with fewer than 100 followers): https://developers.facebook.com/docs/instagram-platform/insights
- IG User insights reference (metrics, periods, `metric_type`, `since`/`until` as Unix
  timestamps "inclusive", data "delayed up to 48 hours"): https://developers.facebook.com/docs/instagram-platform/api-reference/instagram-user/insights
- Page `instagram_business_account` field (User token, `instagram_basic` and
  `pages_show_list`): https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/page
- IG User node (`username`, `name`): https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user
- `/{user-id}/accounts` and field expansion: https://developers.facebook.com/docs/graph-api/reference/user/accounts/,
  https://developers.facebook.com/docs/graph-api/guides/field-expansion
- Permissions reference: https://developers.facebook.com/docs/permissions
- Errors, rate limits, paging: https://developers.facebook.com/docs/graph-api/guides/error-handling,
  https://developers.facebook.com/docs/graph-api/overview/rate-limiting,
  https://developers.facebook.com/docs/graph-api/results

The Meta sign-in itself (dialog, long-lived token, granted permissions) is described in
`../facebook_pages/README.md`.

## What it does

- **Accounts**: `GET /v26.0/me/accounts?fields=id,name,instagram_business_account{id,username,name}`,
  following the `after` cursor while a `next` link appears (at most 20 pages). Pages without
  a linked Instagram professional account are skipped; an account linked to two Pages is
  offered once. It is shown as `@username` and the Page it is linked to.
- **Check**: `GET /v26.0/{ig-user-id}?fields=id` with the person's token.
- **Sync** (`daily_account`, at most 30 days):
  `GET /v26.0/{ig-user-id}/insights?metric=reach&period=day&metric_type=time_series&since=<start, 00:00 UTC>&until=<end + 1 day, 00:00 UTC>`
  with the person's token (read from the vault for the call, never stored). The request and
  the answer are stored as the raw payload, without the `paging` links (they carry the
  token); a payload that would contain the token is refused.
- **Other accounts' videos** (Spark Radar, read 2026-12-28; [Business Discovery](https://developers.facebook.com/docs/instagram-platform/instagram-api-with-facebook-login/business-discovery)):
  `GET /v26.0/{ig-user-id}?fields=business_discovery.username(<handle>){username,name,followers_count,media.limit(50){id,caption,media_type,media_product_type,timestamp,permalink,thumbnail_url,like_count,comments_count,view_count}}`
  with the brand's token, in the connector worker only (`discover`). The handle must be a
  username (letters, numbers, `.`, `_`, at most 30) before it goes into the field list. Only
  VIDEO media is kept; a count Meta leaves out (a hidden like count) is None. An answer
  without `business_discovery` (age-gated) is None. Nothing is stored as a sync.
- **Metric**: `reach` (accounts that saw the account's content that day), one per day.
- **Days**: as on Page insights, a value's `end_time` is the end of the day it covers, so a
  value is for the date before its `end_time` (Meta's example `end_time` is
  `2022-08-01T07:00:00+0000`). Days are the days Meta reports, not necessarily the brand's
  time zone. Values for days outside the window are ignored.

## Missing is not zero

Meta answers with an empty set, not 0, when it has no data (for example, an account with
fewer than 100 followers or a day still being processed): such a day has no number
(`missing`), and it is read again on the next syncs while it is within the 3-day settlement
window. A value that is not a whole non-negative number, an unreadable `end_time`, or an
answer without daily values is refused.

## Errors

The same mapping as Facebook Pages (`mos.connectors.meta_api`): sign in again (190, 102, 10,
3, 200–299), throttled (4, 17, 32, 613, 80001, 80002; 80002 is Instagram's), retry (5xx, 1,
2, 341, 368), otherwise refused. Errors carry only the HTTP status and Meta's code.

## Limits and not done

- **Engagement is not read yet.** Meta documents `total_interactions`, `accounts_engaged`,
  `likes`, `comments`, `shares`, `saves` and `views` only as `total_value`, one total over
  the `since`/`until` range, and does not say how a range maps to its days (the range is
  "inclusive" and the time zone is not stated). Per-day totals would rest on a guess, so
  `engagements` waits for a check against a real account. `views` is also marked "in
  development"; `impressions` is deprecated from v22.0.
- The reference states no longest `since`/`until` range; 30 days per sync is our own limit.
  Meta keeps account metrics for up to 90 days, so older days come back missing.
- People whose Page role comes through Business Manager also need `ads_read` or
  `ads_management`; neither is asked for yet.
- Not tested against a real account: that needs the user's Meta app (with Advanced Access to
  these permissions after App Review). Revoking at Meta on disconnect works as for Facebook Pages (only when no other sign-in of the same person is stored).
- Every call carries `appsecret_proof`, as for Facebook Pages (see its README).
