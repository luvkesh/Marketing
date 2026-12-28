# Meta Marketing API (Meta Ads)

Backlog 7.2. Built so far (7.2.1): the readers for Meta's own ad payloads (`parse.py`),
which the simulated Meta Ads platform (`mos.connectors.simulated.ads`, `simulated_meta_ads`)
answers with, so the same code reads both. The connector that calls the Marketing API waits
for the owner's access (7.2.2): a Meta app with `ads_management` and `ads_read` (app review
and business verification), a Business Manager system user whose token goes in the vault,
and the owner's ad accounts.

Docs read on 2026-12-15 (Graph API v26.0):

- Campaign: https://developers.facebook.com/docs/graph-api/reference/adcampaigngroup/
  (`POST /act_{ad_account_id}/campaigns`; `special_ad_categories` required, `[]` when none
  applies; `objective` one of `OUTCOME_TRAFFIC`, `OUTCOME_SALES`, `OUTCOME_LEADS`,
  `OUTCOME_AWARENESS`, `OUTCOME_ENGAGEMENT`, `OUTCOME_APP_PROMOTION`; `status` `ACTIVE` or
  `PAUSED` at creation; a budget on the campaign or on its ad sets, not both; `spend_cap`
  in the currency's subunit, `922337203685478` removes it; `execution_options` of
  `validate_only` checks a change without making it; errors 613 and 80004 are rate limits
  and 190 an invalid token).
- Ad set: https://developers.facebook.com/documentation/ads-commerce/marketing-api/reference/ad-campaign
  (`daily_budget` int64 "allowed only for ad sets with a duration … longer than 24 hours";
  `lifetime_budget` needs `end_time`; read back as numeric strings with
  `budget_remaining`; `status` ACTIVE, PAUSED, DELETED, ARCHIVED; `effective_status` adds
  CAMPAIGN_PAUSED, IN_PROCESS, WITH_ISSUES; error codes 100, 190, 200, 2500, 2635, 80004).
- Budgets: https://developers.facebook.com/documentation/ads-commerce/marketing-api/bidding/overview/budgets
  ("The amount you set for bid and budget are at ad account currencies minimum
  denomination level, such as cents for USD"; on some days "up to 25% more than your daily
  budget may be spent"; a daily budget is paced per day, a lifetime budget over the ad
  set's lifetime).
- Currencies: https://developers.facebook.com/documentation/ads-commerce/marketing-api/currencies
  (each currency's offset: 1 for CLP, COP, CRC, HUF, IDR, ISK, JPY, KRW, PYG, TWD and VND,
  100 for every other, INR, USD and BHD included). `parse.budget_minor` and
  `parse.budget_value` convert between Meta's amount and ISO 4217 minor units through the
  offset and the currency's exponent, so HUF 5,000 is 500,000 fillér and BHD 12.34 is
  12,340 fils, with no float; a cap written to Meta is rounded down.
- Ad account: https://developers.facebook.com/documentation/ads-commerce/marketing-api/reference/ad-account
  (`currency`, `timezone_name`, `amount_spent`, `spend_cap` ("0" is none),
  `account_status` 1 active, 2 disabled, 3 unsettled, 7 pending risk review, 9 in grace
  period, 101 closed; any other reads as disabled).
- Insights: https://developers.facebook.com/documentation/ads-commerce/marketing-api/insights.md
  (`/{id}/insights`, numbers as strings, `"spend": "5339.5"` in currency units; read here
  per campaign and day with `level=campaign&time_increment=1`, `date_start` equal to
  `date_stop`; spend rounds half up to the minor unit).
- Error handling and rate limiting (shared with the other Meta connectors, see
  `mos.connectors.meta_api`): codes 4, 17, 32, 613 and 80004 wait and retry; 1, 2, 341 and
  368 are transient; 3, 10, 102, 190 and 200 to 299 need a new sign-in.

- Ad Campaign Learning Stage Info (read 2026-12-15):
  https://developers.facebook.com/docs/marketing-api/reference/ad-campaign-learning-stage-info
  (per ad set: `status` LEARNING, "The ad set exited the learning phase" SUCCESS, FAIL "isn't
  generating enough results to exit the learning phase"; `conversions` since the last
  significant edit; `last_sig_edit_ts`). The product holds only a pause or a resume for
  `Ads.learning_days` (7) after a launch (backlog 7.4.2); the live connector can read this
  field to show the platform's own state.
- Pausing and resuming (read 2026-12-15, the Campaign page above): "You can update a
  Campaign by making a POST request to `/{campaign_id}`"; `status` is ACTIVE, PAUSED,
  DELETED or ARCHIVED ("Only `ACTIVE` and `PAUSED` are valid during creation. Other
  statuses can be used for update"); "If this status is `PAUSED`, all its active ad sets
  and ads will be paused and have an effective status `CAMPAIGN_PAUSED`". `ads.pause` sets
  PAUSED and `ads.resume` ACTIVE; the twin reads the campaign back for either (backlog
  7.4.3).

Not stated on the pages read, to settle with the live connector (7.2.2): how many days
Insights restate spend (the twin restates three), whether a campaign's tag in its name is
the best way to find it again (the twin finds a campaign by `[mos <tag>]` at the end of its
name, `mos.connectors.ads.tagged`), and Meta's weekly limit on daily budgets.

## Ad sets, ads and creative (backlog 7.4.2 part 2)

Docs read on 2026-12-17 (Graph API v26.0):

- Ad set: https://developers.facebook.com/documentation/ads-commerce/marketing-api/reference/ad-campaign.md
  (`POST /act_{ad_account_id}/adsets` with `name`, `campaign_id`, `billing_event`
  (IMPRESSIONS, LINK_CLICKS, …), `optimization_goal` (LINK_CLICKS, REACH, …),
  `bid_strategy` (LOWEST_COST_WITHOUT_CAP needs no `bid_amount`), `targeting`, `status`
  (ACTIVE or PAUSED at creation), `start_time`/`end_time`; updated by `POST /{ad_set_id}`,
  whose example changes `targeting`; `learning_stage_info`). The product puts the budget on
  the campaign, so its ad sets carry none ("a budget on the campaign or on its ad sets, not
  both", the campaign page above). Ad sets are made for `OUTCOME_TRAFFIC` (LINK_CLICKS) and
  `OUTCOME_AWARENESS` (REACH) only (`parse.AD_SET_GOALS`), billed by IMPRESSIONS; other
  objectives need promoted objects (a pixel, an app) the product does not hold yet, so their
  campaigns launch without an ad set as before.
- Basic targeting: https://developers.facebook.com/docs/marketing-api/audiences/reference/basic-targeting
  (`geo_locations.countries`, at least one country; `age_min` 13 or more, default 18;
  `age_max` 65 or less; `genders` `[1]` males, `[2]` females, default all; `interests` as
  `{id, name}` found by Targeting Search `type=adinterest`). The product maps only countries,
  ages, genders, locales and interests (`parse.targeting`); a spec read back with anything
  else (regions, cities, behaviors) is refused rather than read as wider.
- Advanced targeting: https://developers.facebook.com/docs/marketing-api/audiences/reference/advanced-targeting
  (`locales`: language ids, "such as 5 for German", from Targeting Search `type=adlocale`;
  at most 50). The live connector looks each language's id up; the twin answers with ids of
  its own.
- Ad: https://developers.facebook.com/documentation/ads-commerce/marketing-api/reference/adgroup
  (`POST /act_{id}/ads` with `name`, `adset_id`, `creative: {"creative_id"}`, `status`
  ACTIVE or PAUSED at creation; `effective_status` adds PENDING_REVIEW, DISAPPROVED,
  CAMPAIGN_PAUSED, ADSET_PAUSED, WITH_ISSUES, …; "Only update fields that were used during
  ad creation can be updated").
- Ad creative: https://developers.facebook.com/documentation/ads-commerce/marketing-api/reference/ad-creative
  (`POST /act_{id}/adcreatives` with `object_story_spec`: `page_id` and `link_data`
  {`link`, `message`, `image_hash`, `call_to_action`}; an existing creative updates only
  `name`, `status`, `adlabels` and `account_id`, so new content is a new creative and a new
  ad: how a creative swap is built, 7.4.3).
- Ad images: https://developers.facebook.com/documentation/ads-commerce/marketing-api/reference/ad-account/adimages.md
  (`POST /act_{id}/adimages` with `bytes` (base64); answers a map of names to `{hash, url,
  …}`, read by `parse.image_hashes`). No size or format limits are stated on that page: the
  twin takes JPEG and PNG.

The live connector also needs the Facebook Page the ads run as (`page_id`), from the
connected account; the twin needs none. Not stated on the pages read: whether a targeting
change on a running ad set restarts learning (the product changes nothing but pauses while
`learning_until` lasts), and video ads (`advideos`): not built.

Creative swaps and audience changes (backlog 7.4.3, docs above, read 2026-12-17): since an
ad creative updates only its name, status and labels, `ads.creative_swap` makes a new
creative and a new ad in the same ad set (paused, read back, turned on) and pauses the old
ad (`POST /{ad_id}` with `status` PAUSED); `ads.audience_change` updates the ad set's
`targeting` (`POST /{ad_set_id}`, as in the ad set page's update example) and reads it back.

States and cities (backlog L.1, read 2026-12-20):

- Basic Targeting: https://developers.facebook.com/docs/marketing-api/audiences/reference/basic-targeting
  (`geo_locations.regions` "State, province, or region" keys, "Limit: 200"; `cities` each
  a `key` with an optional `radius` "from 10 to 50 miles or 17 to 80 kilometers" and
  `distance_unit`, "Limit: 250"; a radius over several places can fail with code 100,
  subcode 1815946).
- Targeting Search: https://developers.facebook.com/documentation/ads-commerce/marketing-api/audiences/reference/targeting-search
  (`type=adgeolocation` with `location_types` `region` or `city`; results carry `key`,
  `name`, `country_code` and, for cities, `region` and `region_id`; "key is a fixed number
  unique per category", other fields "are subject to change").
- The product's places (`mos.core.places`) are found by name and country when the live
  connector sends: a state's ISO 3166-2 name, a city's name in its state. Countries stay in
  `countries`; the product sends no radius and reads one back as unreadable.

## Ads that open a WhatsApp chat or a form (Chat-Click Ads and Form Funnel)

Docs read on 2026-12-28 (the pages' examples use Graph API v24.0 and v25.0; the product
writes v26.0 like the rest of this connector):

- Ads that click to WhatsApp: https://developers.facebook.com/docs/marketing-api/ad-creative/messaging-ads/click-to-whatsapp
  (objectives OUTCOME_ENGAGEMENT, OUTCOME_LEADS, OUTCOME_SALES and OUTCOME_TRAFFIC; ad set
  `destination_type` WHATSAPP, `billing_event` "Must be set to IMPRESSIONS",
  `optimization_goal` CONVERSATIONS (offered for all four), `promoted_object.page_id`
  required and `whatsapp_phone_number` optional; creative `link_data.call_to_action`
  `{"type": "WHATSAPP_MESSAGE", "value": {"app_destination": "WHATSAPP"}}`, link
  `https://api.whatsapp.com/send`, optional `page_welcome_message` (VISUAL_EDITOR,
  version 2, `text_format.customer_action_type` autofill_message or ice_breakers, the
  greeting in `message.text`, up to three ice breakers by `title`); permissions
  ads_management, pages_manage_ads, pages_read_engagement, pages_show_list and a Page token
  of someone who can ADVERTISE on the Page). `parse.link_data`, `parse.welcome_message`,
  `parse.ad_set_fields`.
- Lead Forms for Ads: https://developers.facebook.com/documentation/ads-commerce/marketing-api/guides/lead-ads/create
  (`POST /PAGE_ID/leadgen_forms` with a Page token; campaign OUTCOME_LEADS; ad set
  `billing_event` IMPRESSIONS, `optimization_goal` LEAD_GENERATION, `destination_type`
  ON_AD, `promoted_object` the Page; creative call to action one of APPLY_NOW, DOWNLOAD,
  GET_QUOTE, LEARN_MORE, SIGN_UP, SUBSCRIBE with `value.lead_gen_form_id`, link `fb.me`;
  Meta reviews the ad, PENDING_REVIEW, before it runs).
- Page leadgen_forms reference: https://developers.facebook.com/docs/graph-api/reference/page/leadgen_forms/
  (`name`, `questions` with `type`, `key`, `label`; `privacy_policy` {url, link_text at
  most 70 characters}; `thank_you_page.title`; `custom_disclaimer` with `checkboxes`;
  `block_display_for_non_targeted_viewer`). `parse.lead_form_body`: profile questions
  FULL_NAME, EMAIL, PHONE, CITY; the brand's own as CUSTOM; one optional marketing box,
  never ticked by default.
- Lead ads overview: https://developers.facebook.com/docs/marketing-api/guides/lead-ads/
  (App Review needs leads_retrieval and pages_manage_ads; apps in Development mode cannot
  retrieve leads).

The product makes the form with the ad, in the launch's one `ads.create_campaign` (the
form's key is `<campaign_key>:f1`), and reads its id back from the creative's call to
action (`AdRead.form_ref`, kept as `advertisement.lead_form_ref`). Not stated on the pages
read: how long greeting and ice-breaker texts may be (the product takes 300 and 80
characters) and whether a lead form can be changed once made (the product never changes
one; a new form needs a new campaign).

### Reading the people ads bring (part 2)

Docs read on 2026-12-28:

- Retrieving Leads: https://developers.facebook.com/docs/marketing-api/guides/lead-ads/retrieving/
  (`GET /{form_id}/leads` with `fields=created_time,id,ad_id,form_id,field_data` and
  `filtering` on `time_created`; `GET /{leadgen_id}` for one; `field_data` is a list of
  `{name, values}`; the answers to a form's own checkboxes come only when
  `custom_disclaimer_responses` is asked for, as `{checkbox_key, is_checked}`; needs
  leads_retrieval, pages_manage_metadata, pages_read_engagement, pages_show_list,
  ads_management and a Page token of someone who can ADVERTISE on the Page).
- Webhooks for Lead Ads: https://developers.facebook.com/docs/marketing-api/guides/lead-ads/quickstart/webhooks-integration/
  (object `page`, field `leadgen`, value `{leadgen_id, page_id, form_id, adgroup_id,
  ad_id, created_time}`; the Page is subscribed with `POST /{page_id}/subscribed_apps`
  `subscribed_fields=leadgen`; the body names the lead only, so it is read by its id).
- WhatsApp Cloud API messages webhook: https://developers.facebook.com/docs/whatsapp/cloud-api/webhooks/reference/messages/
  (a message sent through a click-to-WhatsApp ad carries `referral` with `source_type`
  "ad", `source_id` the ad's id, `source_url`, `headline`, `body`, `media_type` and
  `ctwa_clid`).

`parse.lead`, `parse.leads` (refuses a lead of another form), `parse.leadgen_ids` (the
webhook's ids) and the sync resource `ad_leads` (`connectors.ads.LEADS`). The practice
account serves it: 0 to 3 made-up leads a day for each form ad on the days its campaign
was on, `example.com` addresses and made-up numbers, the consent box ticked for about
half, and a `leads` count per campaign and day (0 counted on a day it ran). Not built
yet: the live connector's webhook route and its `/{form_id}/leads` read, which wait for
the owner's Meta app (see "What the owner sets up at Meta" below).

### What the owner sets up at Meta (live, not needed for the practice account)

1. A Meta app (type Business) with App Review passed for ads_management, ads_read,
   pages_manage_ads, pages_read_engagement, pages_show_list, leads_retrieval and
   pages_manage_metadata, and business verification done.
2. The app in Live mode: an app in Development mode cannot retrieve leads.
3. The Facebook Page linked to the WhatsApp Business number the chat ads open.
4. The Page subscribed to the app's `leadgen` webhook (the product will do this with
   `POST /{page_id}/subscribed_apps` once the live connector is built).
5. A system user token for the ad account and Page, kept in the vault (never in code).
