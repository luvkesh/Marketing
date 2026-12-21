# Google Ads API

## Sign-in connector (`connector.py`, 7.2.3 part 1, built 2026-12-21)

A business connects its own Google Ads account with a Google sign-in (scope
`https://www.googleapis.com/auth/adwords`). `accounts` calls
`GET https://googleads.googleapis.com/v26/customers:listAccessibleCustomers` (answer
`resourceNames`, "customers directly accessible by the user authenticating the call") and
names each with a `customer` query, leaving out manager accounts (`customer.manager`) and
accounts it cannot read. `sync` (`campaign_spend`) reads the account's currency and each
campaign's cost, impressions and clicks per day with `googleAds:searchStream`. It is
read-only: it changes no campaign, and the budget ledger is not fed from it yet.

No developer token is sent. The developer token page says "Developer tokens were sunset on
September 9, 2026": the header "is optional and ignored by the API servers", and "Your API
access levels are determined by the Google Cloud project you used to generate your OAuth
credentials" (Test: test accounts only, a production account answers
`CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION`; Explorer: up to 2,880 operations a day on
production accounts, automated review; Basic: brand verification, automated review;
Standard: manual review). The REST auth page still says the header is required for every
call; the newer policy page is followed. So the platform stays off (listed as not set up, a
sign-in refused) until `MOS_GOOGLE_ADS_ENABLED=true`, set once the Google sign-in client's
project has Explorer access or more. The person signs in as a user of the ad account, so no
`login-customer-id` is sent (needed only when a manager account calls a client account).
Network errors are raised without their cause, so the access token never reaches a log.

Docs read on 2026-12-21: https://developers.google.com/google-ads/api/docs/api-policy/developer-token,
https://developers.google.com/google-ads/api/rest/auth,
https://developers.google.com/google-ads/api/rest/examples, and the v26 protos
https://github.com/googleapis/googleapis/blob/master/google/ads/googleads/v26/services/customer_service.proto
(`ListAccessibleCustomers`, `get: "/v26/customers:listAccessibleCustomers"`) and
https://github.com/googleapis/googleapis/blob/master/google/ads/googleads/v26/resources/customer.proto
(`descriptive_name`, `manager`).

## Readers and twin (7.2.1)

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

## Ad groups and their audience (backlog 7.4.2 part 2)

Docs read on 2026-12-17 (API v26). developers.google.com is not reachable from the build
environment's network; the pages below were read through a search tool, and reference pages
whose body it could not show are marked.

- Search campaigns, getting started: https://developers.google.com/google-ads/api/docs/campaigns/search-campaigns/getting-started
  (CampaignBudget, Campaign (start PAUSED), CampaignCriterion for locations, AdGroup with
  `type` `SEARCH_STANDARD` and `status`, AdGroupCriterion keywords, AdGroupAd with
  `ad.final_urls` and `ad.responsive_search_ad`: 3 to 15 headlines and 2 to 4
  descriptions; Search campaigns take no `CampaignCriterion.language`: it fails with
  `ContextError.OPERATION_NOT_PERMITTED_FOR_CONTEXT`). Language targeting on Search went in
  September 2026: https://developers.google.com/ads/blog/posts/2026/08/google-ads-language-targeting-changes
  ("Ads match based on the language of the ads themselves"). So Google ad groups here take
  no languages, and no interests (not read).
- Demographic criteria sample: https://developers.google.com/google-ads/api/samples/add-demographic-targeting-criteria
  (`AdGroupCriterion` with `GenderInfo` `MALE`, and `AgeRangeInfo` `AGE_RANGE_18_24` with
  `negative` true). The product writes ages as negative criteria for the ranges left out and
  genders as positive criteria, as the sample does. The AgeRangeType reference page
  (https://developers.google.com/google-ads/api/reference/rpc/v26/AgeRangeTypeEnum.AgeRangeType)
  did not show its values in the tool; `AGE_RANGE_18_24`, `25_34`, `35_44`, `45_54`,
  `55_64` and `65_UP` were matched by a search on that page, and `FEMALE` beside `MALE` is
  the GenderType value the live connector must confirm (7.2.3). Ages are therefore whole
  ranges (`Ads.age_steps`), and a draft whose ages do not start and end on them is refused.
- Locations: `LocationInfo.geo_target_constant` with a resource name from
  `GeoTargetConstantService.SuggestGeoTargetConstants` (getting-started page above; the geo
  targets page https://developers.google.com/google-ads/api/data/geotargets did not show its
  body). The live connector looks each country's constant up; the twin answers with
  constants of its own, not Google's ids.
- Assets: https://developers.google.com/google-ads/api/docs/assets/working-with-assets and
  https://developers.google.com/google-ads/api/samples/upload-image-asset (an image asset is
  `type` IMAGE with `image_asset.data`, `file_size`, `mime_type`; `MutateAssetsResponse`
  `results[].resourceName`, read by `parse.mutated`; "immutable assets like TextAsset and
  ImageAsset cannot be modified in place"; ads refer to assets by resource name).
- Mutating ads: https://developers.google.com/google-ads/api/docs/ads/mutate-ads
  (AdService updates a responsive search ad's headlines, descriptions and final URLs in
  place; AdGroupAdService sets `status`).

Ads are not made on Google yet: a responsive search ad needs 3 to 15 headlines and 2 to 4
descriptions, which no approved creative format holds (the creative formats of backlog
4.2.1 have no Google Ads format), and the responsive display ad reference page
(https://developers.google.com/google-ads/api/reference/rpc/v26/ResponsiveDisplayAdInfo) did
not show its fields. Ad groups are made only for SEARCH campaigns (`SEARCH_STANDARD`); other
campaign types launch as before, without one.

Audience changes (backlog 7.4.3): the ad group's age and gender criteria and the campaign's
location criteria are replaced (AdGroupCriterionService and CampaignCriterionService
mutates: remove the old, create the new) and read back. Creative swaps are refused on Google
until its ads are built.

States and cities (backlog L.1, read 2026-12-20):
https://developers.google.com/google-ads/api/docs/targeting/location-targeting (a place is
a geo target constant, `geoTargetConstants/{criterion id}`; `SuggestGeoTargetConstants`
takes `locale`, `country_code` and `location_names.names` and answers suggestions whose
`geo_target_constant` has `resource_name`, `name`, `country_code`, `target_type` and
`status` ENABLED or REMOVAL_PLANNED; `ProximityInfo` is a radius around an address, not
used here). The live connector finds a state or city by its name and country and takes only
an ENABLED constant whose country matches; the twin answers with its own ids.
