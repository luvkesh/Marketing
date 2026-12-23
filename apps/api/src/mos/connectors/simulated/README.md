# Simulated social connector (`simulated_social`)

## Shared state (all twins that keep a platform)

The API and each Temporal worker build their own twins. `shared.py` keeps the state of the
twins that hold a platform (publishing, CMS, WhatsApp, email, ads, community posting, CRM,
Search Console sitemaps) in Redis (`settings.redis_url`, key `mos:twin:<platform>`): each
public coroutine runs under a Redis lock for its platform, loads the state first and stores
it when it changed, so a manual "Sync now" in the API reads the posts, templates and pages
the connectors worker made. The plain helpers that change a twin (`edit_on_site`,
`backdate`, `receive`, `discrepancy`, `reset`, ...) do the same. Without Redis a twin keeps
its state in its own process, as before. The test suite turns sharing off
(`MOS_SIMULATED_SHARED_STATE=false` in tests/conftest.py), since it runs every twin in one
process. The stored state is read back by an unpickler that builds only the twins' classes,
the standard containers and dates.

Backlog 2.5.2. A stand-in platform for demos, onboarding and tests. It makes **no network
calls** and has no official documentation to cite; every real connector's README instead
lists the official documentation it was built from and the date it was read (CLAUDE.md
constraint 14).

- **Realm**: serves only `demo` accounts. Any other realm is refused, so its numbers can
  never be stored as live data.
- **Sync** (`daily_metrics`): one row per day with impressions, reach, engagements, clicks,
  sessions, engaged and eligible sessions and conversions. It is an organic page, so it
  reports no spend and no attributed revenue (2026-12-22): ad spend comes only from the ad
  twins below, which also write it to the spend ledger, so Money and Results count the same
  spend. Values come from a hash of the account and date, so the same window always
  returns the same payload. About one day in thirty withholds conversions (`withheld`,
  never 0). Observations are parsed from the raw payload; a payload stored earlier with
  spend parses to the page's own numbers only.
- **Execute**: `content.publish`, `content.edit_published`, `content.delete`,
  `community.reply`, `ads.pause`. The platform id is derived from the idempotency key, so a
  retry returns the same id; `verify_execution` confirms it.
- **Failure injection**: an account reference ending in `:rate_limited` or `:auth_expired`
  makes sync raise that error; an action payload with `"simulate": "fail" | "unknown" |
  "rate_limited"` makes execute fail, return an unknown outcome, or raise.

## Publishing twins (`simulated_<channel>`, backlog 5.4.1)

`publishing.py` adds one twin per social platform (`simulated_instagram`, `simulated_facebook`,
`simulated_linkedin`, `simulated_x`, `simulated_youtube`) under the real channel key, so an
approved adaptation can be published end to end before the platform apps are approved.
Each twin mirrors the platform's documented publishing capabilities (read 2026-12-14; see
the Phase 5 notes in docs/ENGINEERING_BACKLOG.md) and serves only `demo` accounts.

- Every send makes a new post, as on the real platforms (none takes a client idempotency
  key); `sent()` and `posts()` let tests count them. `find_published` finds the posts an
  action made, so the engine can reconcile an `unknown` outcome before retrying.
- Links use `https://simulated.invalid/<channel>/<id>` (a reserved name that never
  resolves).
- Posts live in the twin's state, which every process shares through Redis (see "Shared
  state" below).
- Failure injection: account references ending in `:auth_expired` or `:rate_limited`;
  payload `simulate` of `fail`, `unknown` (made, answer lost), `lost_once` (first send never
  arrives) or `transient_once` (first send raises a transient error).
- Post metrics (backlog 5.5.1): resource `post_metrics` reports each live post made in the
  sync window with its lifetime numbers as of the window's last day (grain `lifetime`,
  entity `post`, the twin's post id). Numbers grow with the post's age and come from its id
  and that day, so a window reads the same numbers again. Each twin reports what its
  platform does (Instagram no link clicks; X and YouTube no reach), withholds reach about
  one read in twelve, and settles after 28 days, which scheduled syncs read again.
- Post comments (backlog 5.6.1): resource `post_comments` reports the comments people left
  on the account's live posts on the window's days (none to three a day per post, drawn
  from the post's id and the day, so a window reads the same comments again), only those
  written after the post and before now: questions, praise, complaints, spam and ones that
  name an always-human topic (a refund threat, a journalist). Ids are `simc_…`, authors
  `simu_…`. `backdate()` makes a post older for tests. The sync stores the response like
  any other; the comments go to the community inbox, not to measurement.
- Replies (backlog 5.6.2): `community.reply` with payload `{post_ref, comment_ref, text,
  reply_id}` adds the account's reply to a comment on its own live post (refused for a
  deleted post, an empty reply, or one longer than the platform takes: X 280, LinkedIn
  1,250, Instagram 2,200, Facebook 8,000, YouTube 10,000 characters; X counted as X
  weighs a post, as `mos.community.replies` does). Like a post, a reply
  is not idempotent at the platform: `find_published` finds the reply a request made (by
  `reply_id`), and `replies()` / `reply_text()` let tests count and read them. Replies are
  not returned by the `post_comments` sync.
- Edits and deletes (backlog 5.3.3): `content.edit_published` (payload `{platform_ref, copy,
  change_id}`; Facebook, LinkedIn and YouTube only) replaces a live post's copy and
  `content.delete` (every twin) takes it down; the read then returns the edited post or
  none. Sending either twice leaves the post the same. Sends are counted by `change_id`,
  so `lost_once` loses only a change's first send.

## Search Console twin: sitemaps (backlog 6.9.4)

`simulated_search_console` also takes `website.sitemap_submit`: it keeps each sitemap
submitted for its property with the time and answers as `sitemaps.get` does, verified by
the real connector's rule. `sitemap_refused` (the account reference's last `:` part) answers
as Google does to a sign-in without the `webmasters` scope (403: signed in again).

## CMS twins (backlog 6.2.1)

`SimulatedSite(cms)` in `website.py`, platform keys `simulated_wordpress`,
`simulated_shopify` and `simulated_webflow`, channel `website`, actions
`website.content_update` and `website.publish_new_page`. Each mirrors what its CMS lets an
API change, as read in the official docs on 2026-12-14 (links in
docs/ENGINEERING_BACKLOG.md, Phase 6): WordPress pages and posts (WooCommerce's cart,
checkout and account pages refused although they are ordinary pages there), Shopify pages
and blog articles (no theme, checkout or policy writes), Webflow CMS items only (static
pages read only). `profile.website` says so (kinds, the address each new page gets,
protected kinds and paths, staging, how a change is verified).

- Each account's site starts with a few pages, protected ones among them, and answers at
  `https://<account>.<cms>.simulated.invalid` (RFC 2606, never resolves); `fetch_public`
  serves its live pages from memory, so verification reads the CMS and the public address.
- `website.publish_new_page`: payload `{kind, slug, fields{title, body, excerpt, meta_title,
  meta_description}, change_id}`. Not idempotent: a second send makes a second page, its
  address suffixed `-2`, as WordPress and Shopify do; `find_made` finds what a change made.
- `website.content_update`: payload `{ref, base_version, fields, change_id}`. Refused when
  the page changed since `base_version`, unless it already reads as asked (a retry after a
  lost answer). Rollback is the same action with the stored fields; with `unpublish: true`
  instead of fields it takes a page off the site and keeps it as a draft (the rollback of a
  new page), verified by the CMS's read (draft) and a 404 at the public address.
- `profile.website.fields` lists the fields the twins write (title, body, excerpt,
  meta_title, meta_description; no canonical): a draft that sets another is refused.
- Writes to protected kinds or pages are refused by the twin itself (`PermanentError`), a
  second check after `mos.website.zones`.
- Failure injection as for the publishing twins, plus `stale_public`: the change is made
  but the public address keeps serving the page as it was before (a cache), so
  verification fails, until the page reads as that again (a rollback verifies).
- Found at once (backlog 6.9.4): each twin serves its own sitemap at `/sitemap.xml` (a
  sitemaps.org `<urlset>` of its live pages, each with a `lastmod`), read back with
  `read_sitemap`, as WordPress core, Shopify and Webflow list new pages themselves; the
  product never writes a sitemap. Each twin also serves `/llms.txt` (llmstxt.org: an H1, a
  summary, `## Pages` with `- [title](url): summary`); a new page sent with `llms_txt: true`
  is added to it in the same execution and taken out when unpublished. `sitemap_stale`: the
  sitemap leaves out the pages the product made (a cached sitemap), so a new page does not
  verify. Real CMSs: WordPress serves no `llms.txt` without a plugin, and Shopify and
  Webflow serve no root files beyond their own `robots.txt` and sitemap, so a real
  connector sets `llms_txt` only once its CMS can serve the file (to be read in its docs).
- `website.indexnow_notify` (payload `key`, `urls`; backlog 6.9.4): the twin keeps the
  key file at `/<key>.txt` from then on and sends through the real `IndexNowClient` to a
  twin endpoint (`indexnow.py`) that reads the key file back from the twin site, answering
  400, 422, 403 or 200 as the IndexNow documentation says. `indexnow_rejected`: the CMS does
  not keep the key file (403); `indexnow_down`: 503 (unknown).
- A new page sent with `structured_data` (one JSON array, `<` escaped; backlog 6.10.4)
  keeps it and serves it in a `<script type="application/ld+json">` element of its head;
  verification compares the whole page as served.
- `edit_on_site()` changes a page as a person in the CMS would; `made()` and `sent()` count
  pages and sends for tests.

## Email provider twin (`simulated_email`, backlog 6.5.5)

`SimulatedEmail` in `email.py`, platform key `simulated_email`, channel `email`, action
`email.send` (batched: one gateway decision per campaign, one execution per batch, sent
with `send(account, action, messages)`; `execute` refuses). It stands in for the provider
the owner chooses (OD-12; Amazon SES v2 recommended, read 2026-12-14) and sends nothing
anywhere: messages stay in the twin's shared state (`sent()`, `times_sent()` for tests).

- Each account sends as `<account>.mail.simulated.invalid`; `domain()` reports SPF, DKIM
  and DMARC, all present unless the account reference ends in `:no_spf`, `:no_dkim` or
  `:no_dmarc`.
- One recipient per message, `max_batch` 50 messages per call. A whole batch is refused,
  before anything is sent, when a message lacks `List-Unsubscribe` (an HTTPS link, or the
  local web app's `http://localhost` in local runs) or
  `List-Unsubscribe-Post: List-Unsubscribe=One-Click` (RFC 8058), is from another domain,
  or carries content other than the decided `content_hash`.
- Like SES it takes no idempotency key: the same message sent twice is sent twice, so the
  engine never resends a message whose outcome is unknown.
- Failure injection: `:auth_expired` and `:rate_limited` accounts; recipients `fail+…`
  (refused, mailbox not found) and `lost+…` (sent, answer lost: `unknown`); payload
  `"simulate": "transient"` (the connection drops after the first message is sent).
- Email campaigns (`mos.email`, 6.5.3) through a simulated account have the demo realm and
  reach demo contacts only (contacts added or imported with `data_realm: demo`).
- Events (resource `email_events`, 6.5.4), as SES publishes them through a configuration
  set's event destination: a `delivery` a second after each message it took, unless the
  recipient is `bounce+…` (a permanent bounce), `soft+…` (a transient bounce) or
  `complain+…` (delivered, then a complaint a minute later). A `lost+…` message is still
  delivered, so its event settles it. The sync reads the events of the window's days
  (UTC), each with a stable id, the message's key and the provider's message id, never the
  address. Connecting a twin account creates its data source, so the scheduled sync reads
  them hourly.
- Numbers (6.5.6): the same payload lists a `send` event per message taken, and the sync
  reports per campaign (the message's `campaign_ref`, as SES message tags carry it) and
  day `emails_sent`, `emails_delivered`, `emails_bounced`, `emails_soft_bounced` and
  `emails_complained` (0 when none), entity `email_campaign`, read from the stored
  payload; `settlement_days` 2. No opens or clicks: messages carry no tracking.


## Core Web Vitals twin (`simulated_web_vitals`, P6 6.3.1)

Stands in for the Chrome UX Report API (field numbers) and the PageSpeed Insights API
(lab runs), whose answers it mirrors as documented (read 2026-12-14:
https://developer.chrome.com/docs/crux/api and
https://developers.google.com/speed/docs/insights/rest/v5/pagespeedapi/runpagespeed;
`mos.connectors.web_vitals` reads both). Demo realm only, no network calls.

- The account reference is the site's domain, read as the origin `https://<domain>`;
  a site's Core Web Vitals account is the one whose reference is the site's domain.
- The sync (resource `field_vitals`, daily, freshness 72 hours) reads one CrUX record per
  address (the origin and the tracked pages) and form factor (phone, desktop), its 28 days
  ending on the window's last day. Numbers are made up from a hash of the address and the
  day; phones are 1.4 times slower than desktops.
- A lab run (`lab_run`) is one PageSpeed answer for one page: LCP, CLS and total blocking
  time from `lighthouseResult.audits`, on the day it ran. The answer also carries an
  absurd `loadingExperience` (field data PageSpeed still includes), which is never read.
- No data: a 404 NOT_FOUND answer (the standard Google API error body; the CrUX page does
  not show it, so the live connector confirms it) for the account `:no_data` and for pages
  whose path contains `nodata`; a record without INP for paths containing `no-inp`; both
  are stored as missing, never zero. A lab run of a path containing `lab-fails` is refused.
  `:auth_expired` and `:rate_limited` accounts refuse every call.

## Page numbers twins (`simulated_search_console`, `simulated_analytics`, P6 6.3.2)

Stand in for the real connectors' page resources (Search Console `page_search`, Google
Analytics `page_traffic`). Each builds its answer in the shape the real API documents and
parses it with the real connector's parser, so zero and missing follow the same rules.
Demo realm only, no network calls; numbers are made up from a hash of the page and the day.

- `simulated_search_console` (channel `organic_search`): the account reference is a domain,
  read as the domain property `sc-domain:<domain>`, so it reads pages on the domain and its
  subdomains. Yesterday and today have no final data yet (missing); a page is not listed on
  about one day in seven, which is a zero for it on a final day.
- `simulated_analytics` (channel `website`): any HTTPS page. Today is not processed yet
  (missing); a page with no sessions on a processed day is a zero.
- A page whose path contains `nodata` is never listed: zero every day. The account
  reference's last `:` part: `auth_expired` and `rate_limited` refuse every call;
  `sampled` (Analytics) marks the pages report sampled, so every number is missing;
  `thresholded` (Analytics) withholds pages with fewer than ten sessions on a day.

## Ads twins (`simulated_meta_ads`, `simulated_google_ads`, P7 7.2.1)

`ads.py` stands in for the brand's ad accounts under the channels `meta_ads` and
`google_ads`, in the platforms' own shapes, read by the real readers
(`mos.connectors.meta_ads.parse`, `mos.connectors.google_ads.parse`; their READMEs list the
docs read). Demo realm only, no network calls, everything in the twin's shared state. Days are
the ad account's, in Asia/Kolkata; the account's currency is the integration account's.

- Actions take the product's own payloads (`mos.connectors.ads`): `ads.create_campaign`
  makes the campaign paused, with Meta's spend cap set to what was reserved, reads it back
  and only then turns it on; one whose budget could spend more than was reserved, in
  another currency or on other days is refused. `ads.budget_change` sets the budget from
  a day on (Meta raises the cap to what was spent plus the new reservation; the budget's
  kind cannot change). `ads.pause` stops it. Meta takes a daily budget only for more than a
  day; Google offers a total budget only for Search, Video, Performance Max, Demand Gen and
  Shopping, and refuses a second campaign of the same name.
- Spend runs on `clock` (tests set it): most days 55% to 130% of a daily budget, about one
  in seven up to the day's most (Meta 125%, Google 200%), a Google month never past 30.4
  times the budget, never past Meta's cap or a lifetime total, only on days the campaign
  was on. Today reads as the share of the day gone by; the last three days read at 85%,
  90% and 95% and are restated upwards (`settlement_days` 3).
- Resource `campaign_spend`: spend, impressions and clicks per campaign and day (entity
  `ad_campaign`, the platform's campaign id or resource name) into measurement.
- Each account starts with a paused campaign the brand ran itself before connecting: 30
  days at 2,000 currency units a day, ending the day before the account was first used.
- Failure injection: account references ending in `:auth_expired` or `:rate_limited`
  answer with the platform's error body (Meta 190 and 80004; Google UNAUTHENTICATED and
  RESOURCE_EXHAUSTED); `:lost` makes the campaign and loses the answer, so `find_made`
  must find it (by its tag) before another is made; `discrepancy()` adds to what the
  platform reports for a day, for reconciliation tests (7.5.1).

## Discovery twins (`simulated_reddit`, `simulated_discord`, `simulated_stackexchange`, `simulated_hackernews`, `simulated_web`; backlog 6.8)

`discovery.py` adds one read-only twin per platform a brand's community can be on
(`mos.connectors.discovery`). They serve only `demo` sources and make no network calls.
`find` returns, for each search term and day since the time asked, none to two threads
drawn from the source's place, the term and the day (so a second read returns the same
threads): questions about the term, threads that only mention it, and one unrelated thread a
day. Ids are `sim…`, authors `simu_…`, links `https://simulated.invalid/<platform>/…`.
Engagement is a score and a comment count. What a live reader needs from the owner is in
each twin's `needs`: Reddit's approval of the brand's app; the brand's Discord app with the
Message Content intent, installed by each server; an optional Stack Exchange key; a web
search API (OD-04).

Hacker News stays a twin for now: its search API's documentation page
(https://hn.algolia.com/api, tried 2026-12-17) renders only with JavaScript and the host is
not reachable from the build environment, so no live reader was written from second-hand
summaries. To build it, read that page and record the endpoints and fields here.

## Community posting twins (`simulated_reddit`, `simulated_discord`; backlog 6.8.4)

`community_posting.py`: the brand's Reddit account (of an approved app) and its Discord app
in a server that installed it, under the channel keys `reddit` and `discord`. Demo accounts
only, no network. Action `community.external_reply` with payload `{reply_id, thread_ref,
place, text}` posts one reply; a second send with the same `reply_id` returns the same
reply (the twin finds it by id, as the real connectors will have to by reading the thread),
so an attempt after a lost answer posts nothing new. Refused: empty text, longer than the
platform takes (Reddit 10,000, Discord 2,000 characters), `"simulate": "fail"`;
`"simulate": "unknown"` posts and loses the answer. `verify_execution` reads the reply back
and gives its address (`https://simulated.invalid/reddit/r/<sub>/comments/<thread>/_/<id>`).
`replies()` and `reply_text()` let tests count and read them.

Reply numbers (backlog 6.8.5): resource `reply_metrics` on the posting twins reports each
reply the account made up to the window's end with its lifetime numbers as of that day
(grain `lifetime`, entity `community_reply`, the twin's reply id): Reddit `reply_score` and
`reply_answers`, Discord `reply_score` (reactions) only. Numbers grow with the reply's age
for a week and come from its id, so a window reads the same numbers again.

## Google Business Profile listing upkeep (`simulated_google_business`)

`listing.py` adds posts, opening hours and photos to the Google Business Profile twin (which
also reads reviews and sends review replies, `reviews.py`). Demo accounts only, no network
calls. Official documentation read on 2026-12-19:

- Posts: https://developers.google.com/my-business/reference/rest/v4/accounts.locations.localPosts
  (`topicType` STANDARD, EVENT, OFFER or ALERT; `event` is required for EVENT and OFFER;
  `callToAction` is ignored for OFFER and carries no `url` for CALL; `offer` has
  `couponCode`, `redeemOnlineUrl` and `termsConditions`; a post's media is given only by
  `sourceUrl`; `state` LIVE, REJECTED, PROCESSING or SCHEDULED).
- Hours: https://developers.google.com/my-business/reference/businessinformation/rest/v1/accounts.locations
  (`regularHours.periods` with `openDay`, `openTime`, `closeDay`, `closeTime`;
  `specialHours.specialHourPeriods` with `startDate`, `openTime`, `closeTime`, `closed`,
  which cannot be set without regular hours; `metadata.hasPendingEdits` when Google holds
  an edit).
- Photos: https://developers.google.com/my-business/reference/rest/v4/accounts.locations.media
  and https://developers.google.com/my-business/content/upload-photos (`mediaFormat` PHOTO,
  `locationAssociation.category`, `sourceUrl` or `dataRef` from `media:startUpload`; other
  than COVER and PROFILE at least 250 px on the short edge and 10,240 bytes).
- Questions and answers: https://developers.google.com/my-business/content/sunset-dates and
  https://developers.google.com/my-business/content/qanda/change-log (support ended
  2025-09-15, discontinued 2025-11-03, no replacement). Not built, and not to be built by
  any other means.

Actions `content.listing_post`, `content.listing_hours` and `content.listing_photo`: the
twin builds the request Google's API takes (`request_body`), refuses what Google refuses
(an offer with no title or days, a button without a link, closing before opening, an
unknown photo category, a photo too small) and keeps the request as its raw response. The
platform id comes from the account and the request, so the same request asked again is
the same post, hours or photo. Payload `simulate` of `fail` or `unknown` as for the other
twins.

For the live connector (backlog L.4): Google takes no idempotency key for a post or a
photo, so it must look for the one it made (`localPosts.list`, `media.list`) before
sending again after an unknown outcome; `specialHours` is replaced as a whole by a patch,
so it must read the days already set and send them with the new one.
