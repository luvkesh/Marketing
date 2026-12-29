# Facebook Pages connector (`facebook_pages`)

Backlog 2.6.5 (Meta insights, read) and real publishing (2026-12-27, owner: "Let's make FB
insta truly connectable"). Reads a brand's Facebook Page results with a Meta sign-in
(Facebook Login; permissions `pages_show_list`, `pages_read_engagement`, `read_insights`,
`pages_manage_posts`) and publishes posts, photos, videos and reels to the Page through the
Action Gateway. Its accounts fill `meta_insights` measurement sources on channel `facebook`.

## Publishing (read 2026-12-27, Graph API v26.0)

Official pages:
- Pages API posts (permissions, CREATE_CONTENT task, `/feed`, update, delete): https://developers.facebook.com/documentation/pages-api/posts
- Page feed (`message`, `GET /feed` fields, `limit` at most 100): https://developers.facebook.com/docs/graph-api/reference/page/feed/
- Page photos (`url`, `caption`, `published=false`, multi-photo posts with
  `attached_media[n]={"media_fbid":...}`, unpublished photos kept about 24 hours): https://developers.facebook.com/docs/graph-api/reference/page/photos/
- Page videos (`file_url`, `description`, `title`; "pages_manage_posts, pages_read_engagement,
  and pages_show_list"): https://developers.facebook.com/docs/graph-api/reference/page/videos/
- Reels publishing (`/video_reels` start, upload at `rupload.facebook.com` with a `file_url`
  header and `Authorization: OAuth <Page token>`, finish with `video_state=PUBLISHED`;
  "30 API-published posts per 24 hours"; the file host must let `facebookexternalhit/1.1`
  in): https://developers.facebook.com/documentation/video-api/guides/reels-publishing
- Permissions (each needs App Review): https://developers.facebook.com/docs/permissions

What it does, only in the connector worker with an execution token, with the Page's own
token read for the call (`GET /{page-id}?fields=access_token`):

| Format | Calls |
|---|---|
| post, text only | `POST /{page-id}/feed` with `message` |
| post, one photo | `POST /{page-id}/photos` with `url` and `caption`; the post is `post_id` |
| post, 2+ photos | each `POST /{page-id}/photos` with `published=false`, then `POST /{page-id}/feed` with `message` and `attached_media[n]` |
| video | `POST /{page-id}/videos` with `file_url`, `description`, `title` |
| reel | `POST /{page-id}/video_reels` `upload_phase=start`; `POST` to the `upload_url` Meta gives (must be on `rupload.facebook.com`) with `file_url`; `POST /{page-id}/video_reels` `upload_phase=finish`, `video_state=PUBLISHED`, `description` |
| story | not by API here yet: a person posts it |
| edit | `POST /{post-id}` with `message` (a post) or `description` (a video or reel) |
| delete | `DELETE /{post-id}` |

- **Files**: Meta fetches every picture and video itself, from a short-lived (2 hour) link to
  our storage that the engine makes for the one send (`Publishing.fetches_media`,
  `ApprovedAction.media_urls`). A file without an https link is refused before any call.
- **Published means verified**: the post (or video) is read back by id
  (`fields=id,permalink_url,from,...`); it must be the Page's (`from.id`), and a video whose
  `status.video_status` is `error` is not. A video's relative `permalink_url` gets
  `https://www.facebook.com` in front.
- **No double posts**: Meta takes no idempotency key. After a send whose answer was lost the
  engine reads first (`find_published`): a post on `/feed` (videos and reels: `/videos`) with
  the same text made in the last 48 hours is that send's post. A post with no text can't be
  told apart, so the answer is "unknown" and a person looks before anything is sent again.
- **Permissions per account**: an account whose sign-in did not grant `pages_manage_posts`,
  `pages_read_engagement` and `pages_show_list` stays "a person posts it", with the reason
  (`Publishing.scopes`); Pages connected before 2026-12-27 must sign in again.
- **Trying it before App Review** (read 2026-12-27): "Business, Consumer, and Gaming apps
  are automatically approved for Standard Access", and "Permissions with Standard Access can
  only be requested from app users who have a role on the requesting app"
  ([Access Levels](https://developers.facebook.com/docs/graph-api/overview/access-levels)).
  A Development mode app "can only request permissions from role users", and "Test data
  such as test posts is visible only to role users"
  ([App Modes](https://developers.facebook.com/documentation/development/build-and-test/app-modes));
  a Dev Mode app also cannot manage Pages its business does not own
  ([Live Mode for production use](https://developers.facebook.com/blog/post/2019/09/23/live-mode-for-production-use/)).
  So a person with a role on the app (Administrator, Developer or Tester) can connect a
  Page they manage, and the Instagram account linked to it, and post for real before App
  Review. If the post is seen only by role users while the app is in Development mode,
  switch the app to Live: Standard Access still works for role users there. App Review
  (Advanced Access) is what lets every other business connect.
- **Not done**: Facebook stories (Page Stories API not read yet), link previews (`link`),
  alt text, Page Publishing Authorization prompts (Meta refuses the post with its code, shown
  as a refusal), and a run against a real Page.

## Comments (read 2026-12-29, Graph API v26.0)

Sources: [Object comments edge](https://developers.facebook.com/docs/graph-api/reference/object/comments),
[Comment](https://developers.facebook.com/docs/graph-api/reference/comment),
[Pages API comments](https://developers.facebook.com/docs/pages-api/comments-mentions).
Code: `mos.connectors.meta_comments`.

- **Read** (`post_comments`, also every couple of minutes while First Hello is on, and at once
  on a webhook notice), with the Page's own token: `GET /{page-id}/posts?fields=id,created_time&limit=25`,
  then for each post of the last 30 days
  `GET /{post-id}/comments?fields=id,message,created_time,from{id,name},parent{id}&filter=stream&limit=50`
  (`stream` returns replies too, each with its `parent`; at most 4 pages, oldest first, so
  a post with more than 200 comments is read only in part). `from.id` is the commenter's
  Page-scoped id; a commenter Meta does not name is kept as `meta:unknown`. The Page's own
  comments are left out.
- **Permissions**: `pages_read_engagement`, `pages_read_user_content`; replying as the Page
  `pages_manage_engagement` (or the MODERATE task). The two comment permissions are asked
  for at sign-in but not required: without them the read is refused with that reason and
  the Page is NOT marked expired.
- **Reply** (`community.reply`, gateway and connector worker only): `POST /{comment-id}/comments`
  with `message` and the Page's token; Meta answers `{"id": …}`. Verified by reading it back
  (made by this Page, same words); a lost answer is found among the comment's replies of
  the last 48 hours.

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
  (same words, from this account, last 48 hours). Longest text: Messenger: "less than 2000 characters".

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

- Graph API versions (v26.0 released 2026-07-29): https://developers.facebook.com/docs/graph-api/changelog/versions
- Manual login flow: https://developers.facebook.com/docs/facebook-login/guides/advanced/manual-flow
- Long-lived tokens: https://developers.facebook.com/docs/facebook-login/guides/access-tokens/get-long-lived
- Facebook Login for Business (`config_id`): https://developers.facebook.com/documentation/facebook-login/facebook-login-for-business
- Granted permissions: https://developers.facebook.com/docs/graph-api/reference/user/permissions/
- Permissions reference: https://developers.facebook.com/docs/permissions
- `/{user-id}/accounts`: https://developers.facebook.com/docs/graph-api/reference/user/accounts/
- Page node (`access_token` returned only to people with a role on the Page): https://developers.facebook.com/docs/graph-api/reference/page/
- Insights edge (metrics, periods, 90-day `since`/`until` limit, deprecations): https://developers.facebook.com/docs/graph-api/reference/insights/
- Page insights guide (`end_time` and `since`): https://developers.facebook.com/docs/platforminsights/page
- InsightsValue: https://developers.facebook.com/docs/graph-api/reference/insights-value/
- Page Insights API updates (impressions replaced by views, 2025-11-15): https://developers.facebook.com/blog/post/2025/08/15/page-insights-api-updates/
- Errors, rate limits, paging: https://developers.facebook.com/docs/graph-api/guides/error-handling,
  https://developers.facebook.com/docs/graph-api/overview/rate-limiting,
  https://developers.facebook.com/docs/graph-api/results

## Sign-in (`mos.connectors.oauth.META`)

- Dialog `https://www.facebook.com/v26.0/dialog/oauth` with `client_id`, `redirect_uri`,
  `state`, `response_type=code` and the permissions as `scope`. When
  `MOS_META_LOGIN_CONFIG_ID` is set, a Facebook Login for Business `config_id` is sent
  instead of `scope`, as Meta recommends for business apps. No PKCE: Meta's documented flow
  for a server holding the app secret has none (its PKCE flow is OIDC-only and in testing).
- The code is exchanged at `GET https://graph.facebook.com/v26.0/oauth/access_token`, and the
  short-lived token is exchanged for a long-lived one (`grant_type=fb_exchange_token`, about
  60 days). Meta issues no refresh token: when the long-lived token nears its end, the
  account is marked expired and a person signs in again ("Sign in again with Facebook").
- The permissions actually granted are read from `/me/permissions` (people can untick some);
  a missing one ends the sign-in with `scope_missing`.

## What it does

- **Accounts**: `GET /v26.0/me/accounts?fields=id,name,category`, following the `after`
  cursor while a `next` link appears (at most 20 pages).
- **Sync** (`daily_page`, at most 89 days): the Page's own token from
  `GET /v26.0/{page-id}?fields=access_token` (read for the call, never stored), then
  `GET /v26.0/{page-id}/insights?metric=page_media_view,page_total_media_view_unique,page_post_engagements&period=day&since=<start>&until=<end + 1 day>`.
  The request and the answer are stored as the raw payload, without the `paging` links
  (they carry the access token); a payload that would contain the Page token is refused.
- **Metrics** (one per day): `impressions` from `page_media_view` (Meta's "views", which
  replaced Page impressions), `reach` from `page_total_media_view_unique` (viewers) and
  `engagements` from `page_post_engagements`.
- **Days**: Meta says the first `end_time` is `since` plus one day, so a value is for the
  date before its `end_time`. Days are the Page's days as Meta reports them, not
  necessarily the brand's time zone.

## Missing is not zero

A day the answer has no value for has no number (`missing`). A value that is not a whole
non-negative number, an unreadable `end_time`, or a non-daily period is refused.

## Signed calls (`appsecret_proof`)

Every Graph call made with a token carries `appsecret_proof`, "a sha256 hash of your access
token, using your app secret as the key" (https://developers.facebook.com/docs/graph-api/securing-requests,
read 2026-12-13): `/me/permissions` at sign-in, the Page listing, the Page token read and the
insights call (signed for the Page token it uses). The connector never holds the app secret:
the sign-in service and the worker hand it a prover (`Account.prove`,
`mos.connectors.oauth.token_prover`) that signs a given token. The app can therefore turn on
"Require App Secret" (App Settings > Advanced), which is recommended.

## Errors (`mos.connectors.meta_api`)

| Meta answer | Connector error | Effect |
|---|---|---|
| code 190, 102, 10, 3, 200–299 | `AuthExpiredError` | account marked expired; a person signs in again |
| code 4, 17, 32, 613, 80001, 80002 | `RateLimitedError` (`estimated_time_to_regain_access` from `X-Business-Use-Case-Usage`, else 15 minutes) | sync retried later |
| HTTP 5xx, code 1, 2, 341, 368, network error | `TransientError` | sync retried |
| anything else | `PermanentError` | sync refused |

Errors carry only the HTTP status and Meta's code, never Meta's message or a token.

## Limits and not done

- Not tested against a real Page: that needs the user's Meta app (with Advanced Access to
  these permissions after App Review) and its redirect URL registered.
- Revoking at Meta (`DELETE /me/permissions`, [Requesting & Revoking Permissions](https://developers.facebook.com/documentation/facebook-login/guides/permissions/request-revoke), read 2026-12-13) happens when the last account using a sign-in is disconnected, and only if no other sign-in of the same person (app-scoped user id from `GET /me?fields=id`, [User](https://developers.facebook.com/docs/graph-api/reference/user/)) is stored: it de-authorizes the app for that person everywhere.
- Instagram account insights are the `instagram` connector (`../instagram/README.md`).
