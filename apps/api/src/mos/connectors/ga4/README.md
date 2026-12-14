# Google Analytics 4 connector (`ga4`)

Backlog 2.6.5. Reads a brand's website traffic from a GA4 property, with a Google sign-in
(scope `analytics.readonly`). Read-only: it has no actions, and `execute` always refuses.

## Official documentation (read 2026-12-13)

- Admin API `accountSummaries.list`:
  https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1beta/accountSummaries/list
- Data API `properties.runReport`:
  https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/runReport
- `RunReportResponse`:
  https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/RunReportResponse
- `ResponseMetaData` (sampling, thresholding, "(other)" rows):
  https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/ResponseMetaData
- Dimensions and metrics (`date`, `sessionDefaultChannelGroup`, `sessions`,
  `engagedSessions`): https://developers.google.com/analytics/devguides/reporting/data/v1/api-schema
- Predefined reports (channel groups): https://developers.google.com/analytics/devguides/reporting/data/v1/predefined-reports
- Data freshness ("Data processing can take 24-48 hours"):
  https://support.google.com/analytics/answer/11198161
- Google sign-in for web server apps (used by `mos.connectors.oauth`), including revoking
  ("Revocation removes all OAuth 2.0 scopes previously granted"):
  https://developers.google.com/identity/protocols/oauth2/web-server
- Read 2026-12-14 for page numbers (6.3.2): dimensions `landingPage` ("The page path
  associated with the first pageview in a session") and `hostName` (api-schema above);
  `FilterExpression` (`andGroup`, `inListFilter` with `values` and `caseSensitive`):
  https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/FilterExpression;
  `keepEmptyRows` (runReport above); the metric `keyEvents`, the new name of `conversions`
  (changelog): https://developers.google.com/analytics/devguides/reporting/data/v1/changelog
- OpenID Connect (the `openid` scope; `sub` names the Google Account and is "never reused"):
  https://developers.google.com/identity/openid-connect/openid-connect

## What it does

- **Accounts** (at sign-in): `GET https://analyticsadmin.googleapis.com/v1beta/accountSummaries`
  with `pageSize=200`, following `nextPageToken` (at most 20 pages). Each property summary
  becomes a choice with reference `properties/<id>`.
- **Sync** (`daily_traffic`, at most 92 days per call): two
  `POST https://analyticsdata.googleapis.com/v1beta/properties/<id>:runReport` calls for the
  window:
  1. dimension `date`, metrics `sessions` and `engagedSessions`, `keepEmptyRows: true`;
  2. dimensions `date` and `sessionDefaultChannelGroup`, metric `sessions`.
  Both requests and both answers are stored unchanged as the raw payload (JSON), and every
  number is parsed from it.
- **Metrics**: `sessions`, `engaged_sessions`, `organic_sessions` (sessions whose default
  channel group is "Organic Search"), one per day, channel `website`.
- **Sync** (`page_traffic`, backlog 6.3.2): for the account's tracked pages
  (`Account.tracked_urls`, any HTTPS page, at most 25), two `runReport` calls: the
  property's days (dimension `date`, metric `sessions`, `keepEmptyRows: true`, so every day
  Google has processed has a row), and dimensions `date`, `hostName`, `landingPage` with
  metrics `sessions` and `keyEvents`, filtered with an `andGroup` of `hostName` in the
  pages' hosts (any case) and `landingPage` in their paths (case-sensitive). Without tracked
  pages nothing is asked for. Metrics `landing_sessions` and `landing_key_events` (entity
  `page`, the URL; KPIs `landing_sessions`, `landing_key_events`,
  `landing_key_event_rate`).

## Missing is not zero

- A day with no row in the daily report: no number (`missing`), or `withheld` when Google
  says the report is subject to privacy thresholds.
- Organic sessions are `0` on a day that has channel rows but none for Organic Search. They
  have no number when Google rolled rows into "(other)" (`dataLossFromOtherRow`), when the
  channel report is thresholded and the row may have been removed (`withheld`), or when the
  day has no channel rows.
- A tracked page with no row on a day the property's days report has is a `0`; a day
  without a row there is `missing`. Under thresholds a page's absent day is `withheld`, and
  when Google rolled rows into "(other)" it is `missing`. Key events written as a decimal
  ("3.0") are read as whole numbers; a fraction is refused.
- A sampled report (`samplingMetadatas` present) is an estimate, so its numbers are stored
  as `missing`, never as measured.
- A report cut short (`rowCount` above the rows returned) or a count that is not a whole
  number is refused.

## Errors

| Google answer | Connector error | Effect |
|---|---|---|
| 401, 403 | `AuthExpiredError` | account marked expired; a person signs in again |
| 429 | `RateLimitedError` (Retry-After, else 60 s) | sync retried later |
| 5xx, network error | `TransientError` | sync retried |
| other 4xx | `PermanentError` | sync refused |

Error messages never contain the access token.

## Sign-in and tokens

The connector never sees a refresh token or the vault. The connector worker
(`mos.integrations.credentials`) opens the stored sign-in, refreshes the access token
five minutes before it ends (sealing the new one in its place), and passes only the access
token in `Account.access_token` for the one call. The API process cannot sync this
platform (409 `sync_in_worker`); syncs run on the AccountSync schedule (every 6 hours).

Every Google sign-in also asks for `openid`, so the token answer says whose Google Account
granted it (`sub`, stored only as a keyed hash). When the last account using a sign-in is
disconnected, the worker revokes the refresh token at Google, which withdraws the whole
grant, but only if no other stored sign-in of the same Google Account exists in any
organization; otherwise it only deletes our copy. Search Console sign-ins work the same way.

## Limits and not done

- Rate limit: 10 calls per property, refilled at one every 5 seconds, shared by all
  workers. Data API quotas are per property; `returnPropertyQuota` is not read yet.
- Google keeps processing recent days for 24 to 48 hours, so the source settles after
  3 days (`settlement_days`): every scheduled sync reads the last four complete days again,
  and changed numbers supersede the earlier ones. The freshness target is 48 hours.
- Not tested against a real property: that needs the customer's Google Cloud OAuth client.
