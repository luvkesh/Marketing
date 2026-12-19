# Google Search Console connector (`search_console`)

Backlogs 2.6.5 and 3.1.6. Reads a brand's organic search results from a Search Console property, with
a Google sign-in (scope `webmasters`). One action (backlog 6.9.4): `website.sitemap_submit`
resubmits the site's sitemap after a new page went live.

## Official documentation (read 2026-12-13)

- `sites.list`: https://developers.google.com/webmaster-tools/v1/sites/list
- Sites resource (`siteUrl`, `permissionLevel`, `sc-domain:` properties):
  https://developers.google.com/webmaster-tools/v1/sites
- `searchAnalytics.query`: https://developers.google.com/webmaster-tools/v1/searchanalytics/query
- Usage limits: https://developers.google.com/webmaster-tools/limits
- Search Analytics guide (read 2026-12-14; query grouping, sort order, row limits):
  https://developers.google.com/webmaster-tools/v1/how-tos/search_analytics
- Getting all your data (read 2026-12-14; anonymized queries, daily row cap, one day at a
  time): https://developers.google.com/webmaster-tools/v1/how-tos/all-your-data
- `searchAnalytics.query` and "Getting all your data" read again 2026-12-17 (backlog 6.10.3):
  rows may be grouped by several dimensions, never one twice; `rowLimit` 1 to 25,000,
  default 1,000; "If you filter or group by page, choose auto"; when grouping by page and/or
  query "some data may be dropped"; at most 50,000 rows a day per search type, sorted by
  clicks.
- Sitemaps resource (read 2026-12-17; `path`, `lastSubmitted`, `isPending`):
  https://developers.google.com/webmaster-tools/v1/sitemaps
- `sitemaps.submit` (read 2026-12-17; PUT, no body, empty answer, scope `webmasters`):
  https://developers.google.com/webmaster-tools/v1/sitemaps/submit
- `sitemaps.get` (read 2026-12-17; `webmasters.readonly` or `webmasters`):
  https://developers.google.com/webmaster-tools/v1/sitemaps/get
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
- **Sync** (`search_queries`, backlog 3.1.6): one call per day of the window (five on a
  scheduled sync, at most 92 on a backfill), each for that one day with
  `dimensions: ["query"]`, `rowLimit: 1000`, `type: "web"`, `dataState: "final"`. Grouping by
  query is one of the costlier reads on the limits page and load grows with the date range,
  so each call covers one day. All the days' requests and answers are stored as one raw
  payload.
- **Per-query metrics** (entity `search_query`, the query text as Google gives it):
  `query_clicks`, `query_impressions`, `query_position_impressions`, one per listed query
  and day. Only the queries Google lists are counted: the top 1,000 a day by clicks, without
  anonymized (rare) queries, and Google may drop rows when grouping by query. Their totals
  are therefore lower than the day's `clicks` and `impressions`; they use their own metric
  keys and are never added to them (KPIs `search_query_clicks`, `search_query_impressions`,
  `search_query_ctr`, `search_query_position`). Queries longer than 200 characters (the
  store's entity reference limit) and blank ones are left out.
- **Sync** (`page_search`, backlog 6.3.2; documentation read 2026-12-14): one query for the
  property's days (`dimensions: ["date"]`, final data), then one per tracked page
  (`Account.tracked_urls`, at most 25) with `dimensions: ["date"]` and
  `dimensionFilterGroups: [{groupType: "and", filters: [{dimension: "page", operator:
  "equals", expression: <url>}]}]` (`equals` is case-sensitive for pages) and
  `aggregationType: "auto"` ("If you filter or group by page, choose auto"). A page is a
  page of the property: on the domain or a subdomain for `sc-domain:` properties, under the
  prefix for URL-prefix properties (HTTPS only). Metrics `page_clicks`, `page_impressions`,
  `page_position_impressions` (entity `page`, the URL; KPIs `page_clicks`,
  `page_impressions`, `page_ctr`, `page_search_position`). Google counts by page
  differently from the property's totals, so they never add up to `clicks`.
- **Sync** (`search_query_pages`, backlog 6.10.3; documentation read 2026-12-17): one call per
  day of the window, each for that one day with `dimensions: ["query", "page"]`,
  `rowLimit: 1000`, `type: "web"`, `dataState: "final"`, `aggregationType: "auto"`. Metrics
  `query_page_clicks`, `query_page_impressions`, `query_page_position_impressions` (entity
  `search_query_page`, the SHA-256 of the query and page, whose texts are the row's
  `dimensions`; KPIs `query_page_clicks`, `query_page_impressions`, `query_page_position`).
  Only the day's top 1,000 pairs by clicks are listed, Google drops some rows when grouping
  by query and page, and anonymized queries are never listed, so a pair not listed has no
  number (missing, not zero) and the totals are never added to query or page totals.
- **Metrics** (channel `organic_search`, one per day): `clicks`, `impressions` and
  `position_impressions`, the day's average position times its impressions, so positions
  combine across days and properties weighted by impressions (KPI `avg_search_position`);
  `ctr` is computed by the KPI registry from clicks and impressions.

- **Action** `website.sitemap_submit` (backlog 6.9.4; payload `sitemap_url`, a page of the
  property, and `submitted_after`): `PUT https://www.googleapis.com/webmasters/v3/sites/
  <site>/sitemaps/<feedpath>`, both URL-encoded, with no body; then
  `GET .../sitemaps/<feedpath>`. Verified when the answer's `path` is the sitemap and its
  `lastSubmitted` is no more than a day before `submitted_after`. Sending it twice is
  harmless. It is sent by the connector worker, which opens the sign-in for the one call.
  The sign-in asks for `webmasters`, because `webmasters.readonly` cannot submit; an
  account signed in before 6.9.4 is refused (403), marked expired and signed in again.

## Missing is not zero

- Google omits days without data, and only final data is asked for, so a day with no row
  has no number (`missing`): it may have had no impressions, or not be final yet.
- A tracked page is listed on a day only when it had impressions: a day the property has
  final data for and the page has no row is a zero for the page; a day the property has no
  row for is missing. A page's day the property does not have is refused.
- A query that is not listed on a day has no observation for that day (missing, not zero):
  it may have had no clicks, been anonymized, or been cut by the row limit.
- A count that is not a whole non-negative number, a position below 1, a row that is not
  one day (or one query), a day outside the window or answered twice, a query listed twice
  on one day, or a window with a day unanswered is refused.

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

- Rate limit: 10 syncs per site, refilled at one a second, shared by all workers (Google
  allows 1,200 queries a minute per site and per user); a `search_queries` sync makes one
  call per day inside its one sync.
- Branded and non-brand splits (`branded_search_impressions`, `gsc_clicks_non_brand`) need
  observations of their own; per-query reports split branded and non-branded queries by
  the brand's search terms (`mos.measurement.search_queries`, 3.1.6 part 2). Pages are not
  read.
- Each scheduled sync reads the last five days again for both resources; the limits page
  advises against re-pulling the same data, so this is a candidate for reading only days
  not yet final once a real property shows the load.
- Not tested against a real property: that needs the customer's Google Cloud OAuth client.
