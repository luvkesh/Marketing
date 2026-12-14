# Google Search Console connector (`search_console`)

Backlog 2.6.5. Reads a brand's organic search results from a Search Console property, with
a Google sign-in (scope `webmasters.readonly`). Read-only: it has no actions, and `execute`
always refuses.

## Official documentation (read 2026-12-13)

- `sites.list`: https://developers.google.com/webmaster-tools/v1/sites/list
- Sites resource (`siteUrl`, `permissionLevel`, `sc-domain:` properties):
  https://developers.google.com/webmaster-tools/v1/sites
- `searchAnalytics.query`: https://developers.google.com/webmaster-tools/v1/searchanalytics/query
- Usage limits: https://developers.google.com/webmaster-tools/limits
- Google sign-in for web server apps (used by `mos.connectors.oauth`):
  https://developers.google.com/identity/protocols/oauth2/web-server

## What it does

- **Accounts** (at sign-in): `GET https://www.googleapis.com/webmasters/v3/sites`. Properties
  where the person is an owner, full user or restricted user become choices; unverified
  users cannot read Search Analytics and are left out, as are references longer than 200
  characters. Domain properties (`sc-domain:example.com`) show as "example.com (domain)".
- **Sync** (`daily_search`, at most 92 days per call): one
  `POST https://www.googleapis.com/webmasters/v3/sites/<site, URL-encoded>/searchAnalytics/query`
  with `dimensions: ["date"]`, `type: "web"`, `dataState: "final"`. The request and the
  answer are stored unchanged as the raw payload (JSON), and every number is parsed from it.
- **Metrics** (channel `organic_search`, one per day): `clicks`, `impressions` and
  `position_impressions`, the day's average position times its impressions, so positions
  combine across days and properties weighted by impressions (KPI `avg_search_position`);
  `ctr` is computed by the KPI registry from clicks and impressions.

## Missing is not zero

- Google omits days without data, and only final data is asked for, so a day with no row
  has no number (`missing`): it may have had no impressions, or not be final yet.
- A count that is not a whole non-negative number, a position below 1, a row that is not
  one day, or a day outside the window is refused.

## Errors

| Google answer | Connector error | Effect |
|---|---|---|
| 401, 403 | `AuthExpiredError` | account marked expired; a person signs in again |
| 429 | `RateLimitedError` (Retry-After, else 15 minutes, the load-quota wait the limits page gives) | sync retried later |
| 5xx, network error | `TransientError` | sync retried |
| other 4xx | `PermanentError` | sync refused |

Error messages never contain the access token. Calls and error mapping are shared with the
GA4 connector (`mos.connectors.google_api`).

## Sign-in and tokens

As for GA4: the connector worker opens the stored sign-in, refreshes the access token and
passes only the access token for one call. The API process cannot sync this platform (409
`sync_in_worker`); syncs run on the AccountSync schedule, every 12 hours, re-reading the
last five complete days (`settlement_days` 4) so days Google finalizes later are picked up.

## Limits and not done

- Rate limit: 10 calls per site, refilled at one a second, shared by all workers (Google
  allows 1,200 queries a minute per site and per user).
- Branded and non-brand splits (`branded_search_impressions`, `gsc_clicks_non_brand`) need
  each brand's branded-query rules, which do not exist yet; queries and pages are not read.
- Not tested against a real property: that needs the customer's Google Cloud OAuth client.
