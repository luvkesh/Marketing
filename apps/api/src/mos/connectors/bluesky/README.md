# Bluesky

Platform key `bluesky`, channel `bluesky`, live realm only. Text posts, with clickable
links, on the business's own Bluesky account. Connected by pasting the handle and an app
password (`TokenSignIn`): Settings, Privacy and security, App passwords. No review needed.
The account reference is the DID; only the app password is sealed.

## Docs read on 2026-12-20

- docs.bsky.app, from https://github.com/bluesky-social/bsky-docs (commit `fd3d7f8`):
  get started https://docs.bsky.app/docs/get-started (`com.atproto.server.createSession`
  with identifier and password gives `accessJwt`, `did`, `handle`; `createRecord` on the
  PDS host, `https://bsky.social` for Bluesky-hosted accounts), posts
  https://docs.bsky.app/docs/advanced-guides/posts, rich text
  https://docs.bsky.app/docs/advanced-guides/post-richtext (facets count UTF-8 bytes),
  rate limits https://docs.bsky.app/docs/advanced-guides/rate-limits (createSession 30 per
  5 minutes and 300 a day per account; writes 5,000 points an hour, a create is 3; 429).
- atproto.com specs, from https://github.com/bluesky-social/atproto-website (commit
  `5faa681`): record keys https://atproto.com/specs/record-key ("these keys can be
  specified by the end user") and TIDs https://atproto.com/specs/tid (13 base32-sortable
  characters, top bit 0, 53 bits of microseconds, 10-bit clock id).
- Lexicons, from https://github.com/bluesky-social/atproto (commit `c359beb`):
  `app.bsky.feed.post` (key `tid`; `text` and `createdAt` required; text at most 300
  graphemes and 3,000 bytes), `app.bsky.richtext.facet` (`#link` with `uri`),
  `com.atproto.repo.createRecord` (`repo`, `collection`, `rkey`, `record`; answers `uri`,
  `cid`), `getRecord` (no sign-in; error `RecordNotFound`), `deleteRecord`,
  `com.atproto.server.createSession` (errors `AccountTakedown`, `AuthFactorTokenRequired`).
  The PDS's own login (`packages/pds/src/account-manager`) takes a handle, an email or a
  DID as the identifier, so writes sign in with the DID and survive a handle change.

## What it does

- `content.publish`: text only, at most 300 characters (code points: stricter than
  graphemes), links made clickable with `#link` facets. The record key is a TID we make
  from the publication's UUIDv7 time and a hash of the account and publication, so every
  attempt of a publication names the same record: Bluesky refuses to make it twice, and
  `find_published` reads it back (`resend="find"`).
- `content.delete`: `deleteRecord`; verified when `getRecord` says `RecordNotFound`.
- Each write opens a session with the app password; the bucket (10, then one every 10 s)
  stays inside createSession's 30 per 5 minutes.
- Errors: 401 or a taken-down account means reconnect, 429 waits until `ratelimit-reset`,
  5xx transient, other 4xx permanent.

Not built: pictures, numbers, replies, accounts on a self-hosted PDS (they would need the
PDS address and `connectors/public_host.py`). The twin in `twin.py` is for tests only.
