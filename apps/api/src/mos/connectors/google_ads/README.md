# Google Ads API

Backlog 7.2. Built so far (7.2.1): the readers for Google's own payloads (`parse.py`),
which the simulated Google Ads platform (`mos.connectors.simulated.ads`,
`simulated_google_ads`) answers with, so the same code reads both. The connector that calls
the API waits for a developer token with Basic or Standard access under a manager account
(sent as `login-customer-id`) and the owner's Google Ads accounts (7.2.3).

Docs read on 2026-12-15 (API v26):

- Create budgets: https://developers.google.com/google-ads/api/docs/campaigns/budgets/create-budgets
  (`CampaignBudgetService.MutateCampaignBudgets`; `amount_micros` with period `DAILY`, an
  average daily budget, or `total_amount_micros` with period `CUSTOM_PERIOD`, a campaign
  total budget: not shared, the campaign needs a start and end time, offered for Demand
  Gen, Performance Max, Search, Standard Shopping and YouTube campaigns; `explicitly_shared`
  is true unless set false; a campaign's budget type cannot change).
- Overdelivery (Google Ads Help): https://support.google.com/google-ads/answer/1704443
  ("On a given day, your campaign might spend up to twice your average daily budget"; in a
  month "you will have spent no more than 30.4 times your average daily budget").
- REST examples: https://developers.google.com/google-ads/api/rest/examples
  (`POST https://googleads.googleapis.com/v26/customers/{id}/googleAds:searchStream` with a
  GAQL `query`; `campaignBudgets:mutate` with `amountMicros`; `campaigns:mutate` with
  `status` `PAUSED`, `advertisingChannelType` and `campaignBudget`; headers
  `Authorization: Bearer`, `login-customer-id`).
- Search and SearchStream: https://developers.google.com/google-ads/api/rest/common/search
  ("The results of a SearchStream API call are wrapped in a JSON array": `parse.rows` reads
  every batch's `results`).
- JSON mappings: https://developers.google.com/google-ads/api/rest/design/json-mappings
  (fields in lowerCamelCase in results; GAQL stays snake_case). 64-bit numbers are decimal
  strings, as the protocol buffers JSON mapping writes them.
- Campaign fields: https://developers.google.com/google-ads/api/fields/v26/campaign
  (`campaign.start_date_time` and `campaign.end_date_time` in v26, no `start_date`;
  `segments.date`).
- API errors: https://developers.google.com/google-ads/api/docs/best-practices/understand-api-errors
  (a Status with `details` of type `GoogleAdsFailure` whose `errors[]` carry `errorCode`;
  retry only `UNAVAILABLE`, `DEADLINE_EXCEEDED`, `INTERNAL`, `UNKNOWN` and `ABORTED`;
  `RESOURCE_EXHAUSTED` waits with backoff; `UNAUTHENTICATED` needs new credentials).

Micros are a millionth of the currency unit, so a minor unit is a whole number of micros
for every currency with an exponent up to 3 and `parse.minor_micros` is exact; reading
`metrics.cost_micros` rounds a remainder below one minor unit half up (the raw payload
keeps the exact value).

Smart Bidding learning (read 2026-12-15): https://support.google.com/google-ads/answer/13020501
says the "Learning" status "never lasts more than 7 days"; a new or reactivated bid
strategy, campaigns or ad groups added to or removed from it, or a significant change of
conversion goals start it, and budget, target, creative or targeting changes never do. The
product still holds only a pause or a resume for `Ads.learning_days` (7) after a launch
(backlog 7.4.2).

Pausing and resuming (read 2026-12-15): https://developers.google.com/google-ads/api/samples/update-campaign
changes a campaign through `CampaignService` mutate with an update mask of the fields it
sets, setting `status` to `PAUSED`. `ads.pause` sets `PAUSED` and `ads.resume` `ENABLED`
(`CampaignStatus`,
https://developers.google.com/google-ads/api/reference/rpc/v26/CampaignStatusEnum.CampaignStatus;
the twin reads `ENABLED`, `PAUSED` and `REMOVED` as on the campaign fields page), and the
campaign is read back for either (backlog 7.4.3).

Not stated on the pages read, to settle with the live connector (7.2.3): how many days
cost data is restated (the twin restates three) and the `quotaErrorDetails.retryDelay`
format (read as seconds, `"30s"`, defaulting to 60).
