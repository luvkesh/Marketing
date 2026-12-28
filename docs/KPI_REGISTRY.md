# KPI Registry Design

Status: Phase 0 draft v0.1.

## 1. What the registry is
A versioned catalogue where each KPI has a key, version, formula, inputs (metric keys with units), unit, direction (higher/lower is better), aggregation rule, default classification and documentation. Changing a formula creates a new version; past calculations keep their version (no retroactive change).

**As built (P2, backlog 2.6.3):** definitions are code-reviewed files `apps/api/src/mos/measurement/kpis/<key>.v<version>.yaml`, shipped inside the API package (so every image carries exactly the registry it was tested with) rather than loaded into a `kpi_definition` table; calculations store `kpi_key` + `version`. `kpis/registry.lock.json` holds a hash of every published version, and tests fail if one changes or disappears. New versions are recorded with `python -m mos.cli kpi-lock`. Formulas are a restricted arithmetic language (input names, whole numbers, `+ - * /`, parentheses), parsed with an allow-list and evaluated in `Decimal`; the loader type-checks money vs numbers against the declared unit. The zero-denominator and missing-input rules below are enforced by the engine for every KPI, so definitions do not repeat them.

```yaml
key: ctr
version: 1
name: Click-through rate
category: engagement
formula: clicks / impressions * 100
unit: percent
direction: higher_is_better
inputs:
  clicks: count
  impressions: count
aggregation: ratio_of_sums          # never average of ratios
cross_channel_sum_allowed: true
classification: calculated
decimals: 2
notes: Impressions definition differs by platform; compare within channel+format baseline.
```

`decimals` applies to every unit but `currency`: a money KPI is given in its currency's own minor-unit decimals (`mos.core.money.exponent`: INR and USD 2, JPY 0, KWD and BHD 3), so yen never show ".00" and fils are never rounded away (fixed 2026-12-22).

## 2. Core formulas (v1)
| Key | Formula | Notes |
|---|---|---|
| er_reach | engagements / reach × 100 | engagement definition per channel profile |
| er_impressions | engagements / impressions × 100 | |
| ctr | clicks / impressions × 100 | link clicks vs all clicks: separate metric keys |
| cpc | spend / clicks | currency of spend |
| cpm | spend / impressions × 1000 | |
| cpl | spend / leads | |
| hunted_leads | Σ hunted_leads (`measured`) | Lead Hunter's daily count of people first seen as a lead (only people already engaging with the brand); per channel and the post that first brought them (entity `first_post`); from `mos.measurement.lead_readings`, source kind `first_party_leads` |
| calls_booked | Σ calls_booked (`measured`) | calls booked with leads that day that are still booked; a cancelled call is withdrawn from its day |
| leads_won | Σ leads_won (`measured`) | leads whose stage became won that day and still is |
| ready_leads | ready_leads (`measured`, not additive) | how many leads were at "ready to buy" on a day: one total per day, as of that day's last round (stage history is not kept, so a past day is never redone); a brand with leads and none ready reads 0; over more than one day it is unavailable |
| cpql | spend / qualified_leads | qualified per org definition (OD-11) |
| cpa | spend / acquisition_actions | action defined per objective |
| cac | acquisition_costs / new_customers | cost scope documented per org; OD-11 decided by the owner 2026-12-18: ad spend plus the brand's AI use (`ai_cost`) over customers whose first order we have is in the period. AI is billed in USD: beside ad spend in another currency it is its own value (AI cost per new customer, `cac_ai`), never converted; in one currency one total |
| roas | attributed_revenue / spend | attribution model + window mandatory in output |
| conversion_rate | conversions / eligible_visits_or_interactions × 100 | denominator declared |
| mer | total_revenue / total_marketing_spend | |
| repeat_purchase_rate | customers_with_repeat / eligible_customers × 100 | |
| net_sentiment | (positive − negative) / classified_mentions × 100 | classifier version recorded; classification is `estimated` |
| publishing_success_rate | verified_publications / attempted_publications × 100 | |
| reply_score | reply_score | P6 6.8.5: a brand reply's score in another community as its platform reports it (Reddit votes, Discord reactions), lifetime snapshot, measured; not summed across channels |
| reply_answers | reply_answers | P6 6.8.5: answers to a brand reply where the platform reports them (Reddit; not Discord, so unavailable there) |
| qa_first_pass_rate | first_review_approved / initially_reviewed × 100 | |
| cost_per_approved_asset | production_costs / approved_assets | |
| marketing_roi | (incremental_contribution_before_marketing − marketing_cost) / marketing_cost | only when incrementality measured; else not shown, or shown as `estimated` with method |
| ltv_observed | Σ historical contribution per cohort customer | `measured`/`calculated` |
| ltv_forecast | model-based | `forecast`, never mixed with observed |
| payback_period | CAC / monthly contribution per customer | |
| search_query_clicks, search_query_impressions | Σ query_clicks, Σ query_impressions | per-query Search Console rows (3.1.6): only the queries Google lists (top 1,000 a day by clicks, no anonymized queries), so lower than clicks and impressions; separate metric keys, never added to them |
| search_query_ctr | query_clicks / query_impressions × 100 | over the listed queries; one query's own rate when read for one query |
| search_query_position | query_position_impressions / query_impressions | impression-weighted, as avg_search_position |
| query_page_clicks, query_page_impressions, query_page_position | Σ query_page_clicks, Σ query_page_impressions, query_page_position_impressions / query_page_impressions | Search Console rows per query and page (6.10.3): only the pairs Google lists (top 1,000 a day by clicks, no anonymized queries, rows dropped when grouping by query and page); separate metric keys, never added to query or page totals |
| email_delivery_rate | emails_delivered / emails_sent × 100 | per email campaign (6.5.6), from the provider's daily counts; delivered to the receiving server, not opened |
| email_bounce_rate | emails_bounced / emails_sent × 100 | hard bounces only (the address is suppressed) |
| email_soft_bounce_rate | emails_soft_bounced / emails_sent × 100 | transient bounces; the address is not suppressed |
| email_complaint_rate | emails_complained / emails_delivered × 100 | spam complaints the provider's feedback loops report; a lower bound, since not every mailbox provider reports them |
| field_lcp_p75_phone, field_inp_p75_phone, field_cls_p75_phone (and `_desktop`) | the metric itself (`measured`, not additive) | Core Web Vitals field data (6.3.1): the Chrome UX Report's 75th percentile of real Chrome users over the 28 days ending on the observation's day, per origin or page; LCP and INP in milliseconds, CLS a unitless score |
| lab_lcp_phone, lab_cls_phone, lab_tbt_phone (and `_desktop`) | the metric itself (`measured`, not additive) | one PageSpeed Insights (Lighthouse) run of one page on one day; a lab load has no INP, and total blocking time is the lab's own measure. Field and lab, and phones and desktops, are separate metric keys, so no value mixes them (P6 exit 3) |
| page_clicks, page_impressions, page_ctr, page_search_position | sum (clicks, impressions; `measured`) and ratio of sums (`calculated`) | one page's Search Console numbers (6.3.2), one row per page (entity `page`, its HTTPS URL) and day. Google counts by page differently from the property's totals, so they have their own metric keys, are never added to clicks or impressions, and never combine across channels |
| platform_conversions, platform_attributed_revenue | Σ conversions, Σ attributed_revenue (`measured`, `cross_channel_sum_allowed: false`) | each ad platform's own count of the conversions and revenue its ads led to (7.6.2), by its own attribution rules; shown per platform labelled `platform_reported` (`mos.measurement.platform_reported`, account rows only), never a total across platforms (P7 exit 4) |
| ai_cost | Σ ai_cost (`calculated`) | the brand's AI calls in the period (`model_usage`, tokens and images the providers reported at the versioned price table), rounded half up to minor units once on the total; calls without a brand are not in it; live only (sample numbers count none); never across currencies (OD-11) |
| ad_spend | Σ ad_spend (`measured`) | what the brand's ad accounts reported spending (`spend_record`), confirmed or still estimated (provisional); adds across platforms in one currency, never across currencies (7.7.1) |
| first_party_roas | first_party_attributed_revenue / ad_spend | the brand's own orders (net of refunds) credited by one attribution model to the ad channels that spent; model and window required in the context; not the platforms' own counts (`roas@1`), not incremental (7.7.1) |
| first_party_attributed_revenue | Σ first_party_attributed_revenue (`calculated`) | the brand's own orders (net of refunds) credited by one attribution model to a channel or one of our campaigns; model and window required in the context; per campaign on the Money page (money comparisons), never the platforms' own counts, not incremental |
| contribution_after_ad_spend | order_margin − ad_spend | only when every order in the period has a margin; marketing cost is ad spend only (7.7.1; OD-11 only widened CAC) |
| landing_sessions, landing_key_events, landing_key_event_rate | sum (`measured`) and ratio of sums (`calculated`) | Google Analytics sessions that began on one page (its landing page) and their key events (formerly conversions; platform-reported, never added to first-party conversions), one row per page and day (6.3.2) |

Full list of PRD §12 metrics is loaded as metric keys (observations) even where no derived KPI exists; brand-survey metrics (aided/unaided awareness, consideration, NPS) are `measured` only when from a configured survey source with sample size stored.

### Search Console query reports (3.1.6)
A query report (`mos.measurement.search_queries`) sums the per-query observations over a period in code: clicks and impressions per query, CTR and impression-weighted position as ratios of sums (none without impressions), and the days the query was listed. A query is **branded** when it contains one of the brand's search terms as whole words after case folding (`aertrip` matches "AerTrip hotels" and "aertrip.com login", not "aertrips"); the terms are stored on the report. Without terms, the branded and non-branded totals are unavailable, never zero. Two sources reporting the same query and day (for example a domain property and a URL-prefix property of the same site) are refused until one is chosen. A report is provisional while a source's settlement window covers its last day. `branded_search_impressions` and `gsc_clicks_non_brand` stay single-input KPIs for now; the report gives the branded split over the listed queries.

### Post baselines (7.3.1)
`mos.measurement.baselines` (method `post_baseline@1`) ranks each verified post against the brand's usual posts: a baseline is one channel, one format, one audience (when the platform reports the numbers for one, observation dimension `audience`) and one data realm, over the posts published in the trailing 90 days. Per post KPI (impressions, er_impressions, er_reach, ctr, each computed from the registry over the post's newest snapshot) it holds the posts that have the number, their median and their median absolute deviation (MAD). A post's **percentile** is the share of the baseline below it with ties counted half (`post_percentile`, unit percent, one decimal); its **robust z-score** is (value − median) / (1.4826 × MAD) (`post_robust_z`, unit score, two decimals). Both are statistics over a registry KPI, not KPIs: they leave in the `MetricValue` envelope (`calculated`, context names the KPI and method, inputs give the value, median, MAD and counts) and are not stored, so they are computed again from the stored observations every time. A post without the number is left out of its baseline and its standing is `unavailable` with the KPI's reason; fewer than 20 posts makes every standing `unavailable` with the count; a MAD of zero makes the z-score `unavailable`. Demo and live posts never share a baseline. Posts are compared at their newest snapshot, so a young post may still grow; standings inherit the post's `provisional` flag.

### Hero score (7.3.2)
`hero_score@1` (`mos.publishing.hero`, code, no model) scores a verified post 0 to 100 from stored inputs: performance 45 (its er_impressions percentile against its baseline), clicks 15 (its ctr percentile), conversions 10 (first-party conversions; missing until 7.6), automatic checks 10 (newest deterministic QA run passed 100, failed 0), brand review 10 (newest AI review, QA stage `final`), asset quality 10 (share of `assets_usable`, `licences_valid`, `text_contrast`, `logo_present` passed; missing for a post with no media). A missing component is left out, never counted as zero: the score is the weighted mean of the components with a value and `coverage` says how much weight they hold; without performance it is `unavailable`. A **hero candidate** has a robust z-score of 2 or more on engagement rate and no failed automatic check. It leaves in the `MetricValue` envelope (`hero_score`, unit score, `calculated`); its stored row (`hero_score` table) holds every input, so it is computed again from the row alone (test).

## Best time to post
`best_time@1` (`mos.measurement.post_timing`, code, no model; posts chosen by `mos.publishing.timing`) suggests the hour of day a brand's own posts on one social channel did best at. It takes the brand's verified posts of the trailing 180 days that have `er_impressions` and went out at least two days ago, groups them by the hour they went out in the brand's time zone, and suggests the hour with the highest median rate. It only suggests when at least 12 posts have the number, at least 2 hours have 3 or more posts each, and the best hour's median is above the median of the posts at every other time; otherwise there is no suggestion and the reason says why. There is no general fallback time: the product has no measured source for one. The two medians leave in the `MetricValue` envelope (`er_impressions`, `calculated`, context `method`, `statistic: median`, `channel`, `over`; `rows` the posts behind each; `provisional` when any post's numbers may still change) and nothing is stored. A post without the number is left out, never counted as zero. Live posts are used when the channel has any, otherwise demo ones, never both, and the answer carries the realm. It is a pattern in past results, not a tested cause, and each answer says so.

## 3. Calculation rules
1. **Ratio of sums**, not mean of ratios, when aggregating across entities/periods.
2. **Currency**: convert at the FX snapshot of the transaction date; record FX source; reporting currency per org.
3. **Refunds**: revenue KPIs net of refunds when refund data source connected; otherwise flagged `limitation: gross revenue`.
4. **Late data**: calculations for a period are `provisional` until the source's settlement window passes (e.g. ads 3 days, GA4 2 days, configurable); dashboards show provisional badge.
5. **Reach**: never summed across platforms as "unique". Cross-platform reach is shown as "sum of platform reach (not deduplicated)".
6. **Conversions**: canonical conversions come from first-party sources (orders/CRM/site events) with `dedup_key`; platform-reported conversions are kept per platform and never added together as a total. As built (7.6.2): the registry lists the platform-reported metric keys (`conversions`, `attributed_revenue`, `landing_key_events`; `registry.PLATFORM_REPORTED`), and the engine makes any KPI of any version that reads one of them `unavailable` over more than one channel, whatever its `cross_channel_sum_allowed` says ("compare per platform"); a test checks every shipped KPI. So `roas@1` and `conversion_rate@1` across channels are unavailable; per channel they are unchanged.
7. **Missing data**: `value_status=missing` → KPI `unavailable` with reason; never coerced to zero.
8. **Discrepancies**: when two sources measure the same thing (e.g. spend in platform vs invoice) both shown with delta; alert if > threshold.
9. **Freshness** (built in P2, 2.6.7): each source has a freshness SLA in hours (connected accounts take their connector's, 36 hours so far; upload sources set their own or none). A source is `fresh` while its last successful sync (`data_source.last_synced_at`) is within the SLA and `stale` after; `never_synced` and `no_sla` say why there is no verdict. A connector sync that finds nothing new still counts, a retried upload does not. Freshness is computed when read, so it is never stored out of date. A value fed by a stale source is shown with a "Stale data" warning; the numbers themselves are unchanged. For connected accounts, the scheduled syncs send one `measurement.source.stale` alert per stale spell (a never-synced source counts from its creation) and `measurement.source.resolved` when it ends (`data_source.stale_alerted_at`). Stale sources will be excluded by the decision engine's data sufficiency gate (ORCHESTRATION_DESIGN.md §5).

## 4. Classification
`measured` (direct from source) · `calculated` (deterministic from measured) · `estimated` (statistical, with CI) · `forecast` (predictive, with horizon and model) · `proxy` (indirect indicator, with what it stands in for) · `unavailable`. UI renders each distinctly (UI_UX_DESIGN_SYSTEM.md §5).

## 5. Provenance
Every `metric_calculation.inputs` lists observation ids; every observation points to `sync_run` → raw payload in object storage. The API's "explain" endpoint returns this tree. Reports embed calculation ids.

## 6. Attribution models
first_touch, last_touch, linear/position-based (only when ≥ configured touchpoint coverage), platform_reported (labelled), experiment_incrementality (geo/holdout/conversion-lift where platform supports), MMM (P8+, only when ≥ 2 years weekly data or equivalent). Attributed revenue and incremental revenue are separate KPIs.

**As built (7.6.2, `mos.commerce.attribution`, method `attribution@1`):** touchpoints come with each first-party order (up to 20: time, landing URL, UTM values, `gclid`/`fbclid`); the ones in the 30 days before the order are eligible. `attribution_record` stores per order and model the share (numerator/denominator) of each touchpoint: first touch (oldest gets 1/1), last touch (newest gets 1/1), linear (1/n each). Reports split each order's net value (after refunds) by the shares in whole minor units, the remainder to the largest fractions first, so an order's credits add up to it exactly; per currency, never across currencies; orders without an eligible touchpoint are listed as unattributed. Linear is `unavailable` with its reason while fewer than the brand's configured share of orders have a touchpoint (`attribution_setting.linear_min_coverage_percent`, 60 unless set). Every report names its model, method, lookback and limitations. Position-based, incrementality and MMM are not built.

## 7. Objective → KPI mapping defaults (editable)
| Objective | Primary KPI | Secondary |
|---|---|---|
| Brand awareness | unique reach (per platform), branded search impressions | share of voice, direct traffic |
| Brand perception | net_sentiment | review rating, survey consideration |
| Engagement | er_reach | saves, shares, watch time |
| Website traffic | organic + referral sessions | engaged sessions |
| Leads | qualified_leads | cpql |
| Sales | first-party revenue | roas (labelled), conversion_rate |
| Profitability | contribution margin | mer, cac |
| Retention | repeat_purchase_rate | churn, NPS |
| Search visibility | GSC impressions/clicks (non-brand) | avg position |
