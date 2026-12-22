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
Read-only: it has no actions, and `execute` always refuses. Its accounts fill
`meta_insights` measurement sources on channel `instagram`.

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
