# Facebook Pages insights connector (`facebook_pages`)

Backlog 2.6.5 (Meta insights, read). Reads a brand's Facebook Page results with a Meta
sign-in (Facebook Login; permissions `pages_show_list`, `pages_read_engagement`,
`read_insights`). Read-only: it has no actions, and `execute` always refuses. Its accounts
fill `meta_insights` measurement sources on channel `facebook`.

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
