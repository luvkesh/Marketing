# Mastodon

Platform key `mastodon`, channel `mastodon`, live realm only. Text posts on the business's
own account, on whichever Mastodon server it uses. Connected by pasting a token
(`TokenSignIn`, CONNECTOR_SDK.md §3): the server's name and an access token the person makes
in their server's settings (Preferences, Development, New application) with the scopes
`read`, `write:statuses` and `write:media`. No platform review is needed.

## Docs read on 2026-12-20

docs.joinmastodon.org was read from its source, the official repository
https://github.com/mastodon/documentation (commit `1fc0e56`, 2026-12-02).

- Getting an access token: https://docs.joinmastodon.org/client/token/
- Verify account credentials, `GET /api/v1/accounts/verify_credentials`:
  https://docs.joinmastodon.org/methods/accounts/#verify_credentials (the account's `id`,
  `acct`, `display_name`; 401 for a bad token).
- Post a new status, `POST /api/v1/statuses`: https://docs.joinmastodon.org/methods/statuses/#create
  (form field `status`, `visibility` public; header `Idempotency-Key`: "any arbitrary string
  to prevent duplicate submissions of the same status ... stored for up to 1 hour").
- View a status `GET /api/v1/statuses/:id` and delete a status `DELETE /api/v1/statuses/:id`:
  https://docs.joinmastodon.org/methods/statuses/ (404 once deleted).
- Rate limits: https://docs.joinmastodon.org/api/rate-limits/ ("All endpoints and methods
  can be called 300 times within 5 minutes" per account; 429 with `X-RateLimit-Reset`).
- Status length: https://docs.joinmastodon.org/entities/Instance/#max_characters (500 by
  default; a server may allow more, we keep to 500).

## What it does

- `content.publish`: text only, at most 500 characters; a post with pictures is refused
  (media upload comes later). Every send carries `Idempotency-Key` =
  `mos-` + SHA-256 of the account and the publication, so a send repeated after a lost
  answer returns the first post (`resend="same_key"`). The engine retries an unknown
  outcome at most 5 times, 30 seconds apart, well inside Mastodon's hour.
- `content.delete`: deletes the post; verified by reading it back (404).
- Verified by reading the post back and checking it belongs to the connected account.
- Every call goes through `mos.connectors.public_host`: the server name is resolved, private
  and reserved addresses are refused (a pasted name can't reach our own network), and the
  call connects to the checked address with TLS for the server's name. No redirects.
- Errors: 401 expired token, 403 missing scope (permanent), 429 rate limited (60 s),
  5xx transient.

Not built: pictures, numbers (no sync resources), replies. The twin in `twin.py` is a mock
HTTP server for tests only.
