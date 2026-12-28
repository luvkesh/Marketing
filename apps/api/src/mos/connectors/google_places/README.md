# Google Places API (New) client (`mos.connectors.google_places`)

Map Grid (`mos.map_grid`, backlog "Map Grid"): where a business comes in Google's local
search results at each point of a grid round its shop. Reads only, with the platform's own
Google Maps Platform API key (`MOS_GOOGLE_PLACES_API_KEY`). It is not a per-business sign-in
and changes nothing at Google, so nothing here goes through the Action Gateway.

## Official documentation (read 2026-12-28)

- Text Search (New): https://developers.google.com/maps/documentation/places/web-service/text-search
- `places.searchText` reference: https://developers.google.com/maps/documentation/places/web-service/reference/rest/v1/places/searchText
- Place Details (New): https://developers.google.com/maps/documentation/places/web-service/place-details
- SKUs and which fields trigger them: https://developers.google.com/maps/billing-and-pricing/sku-details/places
- Prices: https://developers.google.com/maps/billing-and-pricing/pricing
- Policies (attribution, caching): https://developers.google.com/maps/documentation/places/web-service/policies
- Google Maps Platform Terms of Service, 3.2.3: https://cloud.google.com/maps-platform/terms
- Service Specific Terms, Places API section and Google ID caching: https://cloud.google.com/maps-platform/terms/maps-service-terms

## Calls

| What | Call | Field mask | SKU | Price (global list, 2026-12-28) |
| --- | --- | --- | --- | --- |
| Find the business | `POST /v1/places:searchText` | `places.id,places.displayName,places.formattedAddress` | Text Search Pro | 5,000 free a month, then $32 per 1,000 |
| Centre of the grid | `GET /v1/places/{id}` | `location` | Place Details Essentials | 10,000 free a month, then $5 per 1,000 |
| Rank at one point | `POST /v1/places:searchText` with `locationBias.circle` | `places.id,nextPageToken` | Text Search Essentials (IDs Only) | Unlimited, no charge |
| Who is ahead at a point | `GET /v1/places/{id}` per place | `displayName` | Place Details Pro | 5,000 free a month, then $17 per 1,000 |

Headers: `X-Goog-Api-Key`, `X-Goog-FieldMask` (required; no spaces). Text Search pages hold at
most 20 places, `nextPageToken` gives the next page (every other parameter must match), and
the documented most is 60. `locationBias.circle.radius` is 0 to 50,000 metres. A check of a
7 by 7 grid makes 1 Place Details Essentials call and 49 to 147 free ranking calls.

## What the terms let us keep (and what we keep)

- **Place IDs** may be cached ("Google ID Caching", Service Specific Terms). We store the
  business's own place ID, and at each grid point its position and the top three place IDs.
- **Latitude and longitude** from Places may be cached up to 30 days (Places API, Caching).
  We keep none: the centre is read at the start of each check and the grid points are worked
  out from it in memory.
- **Names, addresses, reviews** must not be copied and saved (Terms 3.2.3(a)(iii)). Names are
  read when a person opens a point, shown, and never stored. The "find your business" answers
  are shown once; only the chosen place ID is saved.
- **No non-Google map** (Terms 3.2.3(e), Service Terms Places 14.2): the grid is drawn as
  plain squares, without any map underneath. Places content may be shown without a map
  (Places 14.1) with the Google Maps attribution (policies): the page shows "Google Maps" in
  text, untranslated (`translate="no"`), Roboto 400, #5E5E5E.
- **No scraping** of Google Maps: only the API above is called.

No clause speaks of rank tracking. Our reading: a position worked out in code from place IDs
we may cache is not Places content we copied. Results are those of the API, which the docs say
are not guaranteed to be the same for the same request, and the Maps app tailors results to
each person, so every number is shown as an estimate (classification `proxy`).

## Errors

401/403 `key_refused` (a person must fix the key), 404 `not_found` (the place is gone),
429 `rate_limited` and 5xx or network `unavailable`/`network` (tried again by the worker),
anything else `refused`. Messages never contain the key.

## Twin

`SimulatedPlaces` serves demo checks: no network, the business ranks well near its shop and
worse further out, the same answer for the same input. Rival names are made up and marked
"(sample)" where shown with an address.
