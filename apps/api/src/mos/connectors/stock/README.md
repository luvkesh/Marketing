# Free stock libraries (`mos.connectors.stock`)

Backlog 4.3.4, ADR-029. Read-only clients of free photo, video and sound libraries. A
person searches from the Studio; a chosen item is read again by id from its library, its
file is fetched from that library's own hosts, and it becomes a brand asset through the
usual upload checks with its licence and credit recorded (`mos.creative.stock`). Nothing
is ever posted to a library; no tenant credential is used. Keys are the platform's own
(`MOS_STOCK_*`); a library without its key is off.

Only works a business may use **commercially** and **change** (crop, trim, put words
over), **without** sharing its own post under the same licence, are returned: the
libraries' own licences, CC0, the Public Domain Mark, and CC BY (credit needed).
Non-commercial (NC), no-derivatives (ND) and share-alike (SA) works are left out.

## Official documentation (read 2026-12-20)

| Library | Docs | Terms |
|---|---|---|
| Pexels | https://www.pexels.com/api/documentation/ | https://www.pexels.com/license/, https://help.pexels.com/hc/en-us/articles/360042295174 |
| Unsplash | https://unsplash.com/documentation | https://help.unsplash.com/api-guidelines/unsplash-api-guidelines |
| Pixabay | https://pixabay.com/api/docs/ | same page (caching, hotlinking, attribution) |
| Coverr | https://api.coverr.co/docs/start/, https://api.coverr.co/docs/auth/, https://api.coverr.co/docs/videos/ | https://coverr.co/license |
| Openverse | API source (serializers, licence groups) at https://github.com/WordPress/openverse (`api/api/serializers`, `api/api/constants/licenses.py`) | https://make.wordpress.org/openverse/2022/06/17/mitigating-out-of-terms-api-usage/ |
| Wikimedia Commons | MediaWiki Action API (`generator=search`, `prop=imageinfo`, `extmetadata`) | https://meta.wikimedia.org/wiki/User-Agent_policy |
| Freesound | https://freesound.org/docs/api/resources_apiv2.html, https://freesound.org/docs/api/overview.html | https://freesound.org/docs/api/terms_of_use.html |
| Audius (not built) | https://docs.audius.co | https://audius.co/documents/TermsOfUse.pdf, https://openaudiofoundation.org/open-music-license.pdf |

## Facts used

- **Pexels**: `GET https://api.pexels.com/v1/search` (photos) and `/v1/videos/search`;
  one item `/v1/photos/:id`, `/v1/videos/videos/:id`. Key in `Authorization`. `per_page`
  up to 80 (we ask 20). Photo `src.original`, `photographer`, `alt`; video `video_files`
  (`file_type`, `width`, `link`), `duration` in seconds: we keep the smallest MP4 at least
  1920 wide, else the widest. 200 requests an hour, 20,000 a month by default. Guidelines:
  link to Pexels and credit photographers where possible; no attribution required by the
  licence; do not replicate Pexels.
- **Unsplash**: `GET https://api.unsplash.com/search/photos` (`per_page` up to 30) and
  `/photos/:id`; `Authorization: Client-ID <key>`, `Accept-Version: v1`;
  `content_filter=high`. Results must show the returned `urls` (hotlinked, `ixid` kept);
  the kept file is `urls.raw` resized by Unsplash (`w=2400&fm=jpg&q=85`). When a person
  chooses a photo we call `links.download_location` (counts the download). Credit the
  photographer and Unsplash, linking both with `utm_source=<app>&utm_medium=referral`
  (`MOS_STOCK_UNSPLASH_APP`). Demo keys: 50 requests an hour; production (after Unsplash
  approves the app) 1,000. Do not sell unaltered photos; no Unsplash name or logo as our
  app's name or icon.
- **Pixabay**: `GET https://pixabay.com/api/` and `/api/videos/`, `key`, `q` (≤ 100
  characters), `per_page` 3 to 200, `id` for one item, `safesearch=true`. Photos:
  `largeImageURL` (≤ 1280 px) is kept; full size needs Pixabay's approval. Videos:
  `videos.large|medium|small|tiny` (`url`, `width`, `height`, `size`, `thumbnail`), large
  may be empty, so medium first. 100 requests per 60 s per key. Answers must be cached
  24 hours; image addresses only to show results (we copy chosen files); show users where
  results come from. No sound API.
- **Coverr**: `GET https://api.coverr.co/videos?query=`, `page` from 0, `page_size`,
  `urls=true`; one video `/videos/:id`; key in `x-api-key`. `urls.mp4_download` is signed
  for our key and changes at midnight UTC, so it is read again when chosen (fetching it
  counts the download). Free (demo) key: one "Videos by Coverr" link in the app and a
  "Videos by Coverr (coverr.co)" credit on every post that uses one, so the credit is
  marked as needed. A key is asked for by email (team@coverr.co). No reselling raw files,
  no Content ID claims, no training AI on them.
- **Openverse**: `GET https://api.openverse.org/v1/images/` and `/v1/audio/`, `q`,
  `license=cc0,pdm,by`, `page_size` ≤ 20 anonymously, `mature=false`; one item
  `/v1/images/{id}/`, `/v1/audio/{id}/`. Fields `url`, `foreign_landing_url`, `creator`,
  `license`, `license_version`, `license_url`, `source`, `filetype`, `width`, `height`,
  `thumbnail`, `duration` (ms). Anonymous use is about 1 request a second; high volume
  needs a registered key (`MOS_STOCK_OPENVERSE_TOKEN`, bearer). No scraping. Files live at
  the original providers, so only items on hosts we fetch from are listed (Wikimedia,
  Flickr, Freesound, Jamendo, ccMixter).
- **Wikimedia Commons**: `GET https://commons.wikimedia.org/w/api.php?action=query&
  generator=search&gsrnamespace=6&gsrsearch=<words> filetype:bitmap|audio&prop=imageinfo&
  iiprop=url|size|mime|extmetadata`. Licence from `extmetadata.License` (`cc0`, `pd`,
  `cc-by-4.0` kept; `cc-by-sa-*`, `-nc`, `-nd`, `NonFree` dropped); author from `Artist`
  (HTML, made plain). Photos are kept as Commons' 2400 px thumbnail (`iiurlwidth`). Every
  request names us and a way to reach the operator in `User-Agent`
  (`MOS_STOCK_CONTACT`), as the User-Agent policy requires.
- **Freesound**: `GET https://freesound.org/apiv2/search/` (`query`, `filter`, `fields`,
  `page_size` ≤ 150) and `/apiv2/sounds/<id>/`, `token=<key>`. Filter
  `license:("Attribution" OR "Creative Commons 0")`. Originals need OAuth2 per listener,
  so the kept file is `previews.preview-hq-mp3` (about 128 kbit/s). 60 requests a minute,
  2,000 a day. **The API is free only for non-commercial use**: set
  `MOS_STOCK_FREESOUND_KEY` only once Freesound has agreed to commercial use.

## Not built: Audius

Audius tracks are "All Rights Reserved" unless the artist picks a Creative Commons
licence, the Audius terms say the service "is for active streaming use only, and in no
event is it to be used for downloading", and the Open Music License that covers apps
grants streaming in a music player but not use in ads or marketing videos. Putting an
Audius track into a business's post would most likely break the artist's rights, so it
is left out. Openverse's sounds (Jamendo, ccMixter, Freesound, Wikimedia) and Freesound
cover music and sound effects with licences that allow it.

## Limits and not done

- Not run against the live libraries from here (the build machine cannot reach them);
  tests answer like the documentation (`tests/stock_world.py`).
- Search answers are kept 24 hours in each API process (not shared between processes).
- The credit is recorded on the asset's licence and returned when a file is kept; it is
  not yet added to a post's caption by itself.
- Videos from Commons (WebM, Ogg) are not offered: posts take MP4.
