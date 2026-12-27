# Connector SDK

How to add a platform (backlog 9.7.1). The contract is `apps/api/src/mos/connectors/sdk.py`
(INTEGRATION_MATRIX.md §2, ADR-017); the conformance kit is
`apps/api/tests/connector_conformance.py`; the starting point is the template package
`apps/api/src/mos/connectors/template/`. A marketplace listing for outside developers comes
later; today connectors live in this repository and are reviewed like any other code.

## 1. Start from the template

```
cd apps/api
uv run python -m mos.cli connector-new acme_ads
uv run pytest tests/test_acme_ads.py
```

This writes `src/mos/connectors/acme_ads/` (the connector, its twin, its README) and
`tests/test_acme_ads.py`, renamed from the template. The copy passes the conformance kit
against its twin as it stands. It is not registered and reads an imaginary API until you
build it from the platform's documentation.

## 2. Ground rules (CLAUDE.md)

- **Official docs first (rule 14).** Read the platform's official documentation before
  writing a line. List every page used on the profile (`docs`, `docs_reviewed_on`) and in
  the README with the day it was read, quoting the lines that set limits, data delays and
  error codes. Never invent an endpoint, a field or a limit. Never scrape a site or drive a
  browser against a platform's terms. Write down what the docs do not say as an open
  question in the README instead of guessing.
- **Action Gateway only (rule 2).** A connector's `execute` is called only by the connector
  worker with an `ApprovedAction` the gateway built from a redeemed execution token. Every
  action type a connector lists in `profile.actions` must be in `mos.governance.catalog`,
  in AUTONOMY_POLICY.md and in the gateway matrix tests.
- **No credentials in agents (rule 4).** A connector receives a short-lived access token on
  `Account.access_token` for one call; it never reaches the vault (import-linter enforces
  this) and never logs a token.
- **Published means verified (rule 9).** `verify_execution` reads the platform back; a send
  the platform took but that does not read back is not published.
- **Idempotency (rule 10).** The same `idempotency_key` never makes a second platform
  object. Where the platform takes no key, implement the connector's `find_…` read so the
  engine can ask whether an `unknown` send made something before trying again.
- **Missing is not zero (rule 6).** A day the platform has not processed is `missing`; a
  day it leaves out gives no observation. Never fill a gap with 0.
- **Money (rule 11).** Currency metrics are whole minor units with an ISO currency; parse
  platform strings with `Decimal`, never floats.
- **Raw kept.** `SyncResult.raw` is the platform's answer as it came; every number is
  parsed from it, so measurement can trace any value back.

## 3. The profile

`CapabilityProfile` says what the connector can do; the kit checks it against the
registries:

| Field | Rule |
|---|---|
| `platform`, `version`, `channel` | the platform key (registry key), the connector version, the measurement channel |
| `simulated` | `False` for a real platform (the kit then requires `docs`); `True` only for twins and the template |
| `sync_resources`, `metrics` | each metric is a KPI registry input (`mos.measurement` units) |
| `actions` | each is a gateway action type |
| `rate_limit` | from the documented quota; shared by all workers per account (`mos.connectors.ratelimit`) |
| `freshness_sla_hours`, `sync_interval_hours`, `settlement_days` | from the documented data delays; days that may still change are read again |
| `oauth_provider`, `oauth_scopes` | when a person signs in (`mos.connectors.oauth`); least scopes |
| `token_sign_in` | instead of `oauth_provider`, when a person connects by pasting what the platform's own settings give them (an access token, a webhook link): `TokenField`s (key, label, help, `secret`, a `pattern` checked before the platform is called) and the platform's how-to page. The connector is then a `TokenConnector`: `token_account(fields)` checks the fields with the platform and returns the account and the one secret to seal (`TokenGrant`). `POST …/integrations/tokens` seals it in the vault (kind `api_token`, provider = platform) and connects the account through the gateway like a sign-in; the API never sends it back. `credential_provider` names the vault provider for both kinds |
| `publishing`, `website`, `email`, `whatsapp`, `ads`, `web_vitals`, `page_numbers` | the capability blocks; each one adds its section of the kit. `publishing.resend` says what follows a lost answer: `find` (default; `find_published` looks for the post), `same_key` (the platform takes our idempotency key, so the engine sends again with the same key; the kit checks the same post comes back) or `never` (it can't be found or deduplicated: `find_published` answers `unknown` and a person checks). `publishing.read_back` is False where a post can't be read back (Telegram bots): the send's own answer naming the post is the verification, `read_post` refuses, and the kit checks that. `publishing.fetches_media` is True where the platform fetches the post's files itself from links (Meta's `image_url`, `video_url`, `file_url`): the engine makes a 2-hour download link per file for the one send and passes them as `ApprovedAction.media_urls`, in the order of `payload["media"]` (never stored on the request); the kit's `check_publish(..., media=...)` sends one |

## 4. Errors

Map the platform's answers to the contract's errors so the worker does the right thing:

| Platform says | Raise | Worker |
|---|---|---|
| expired or revoked sign-in (401, invalid token) | `AuthExpiredError` | marks the account expired, asks a person to sign in again |
| rate limit (429, quota codes), with Retry-After | `RateLimitedError(seconds)` | blocks the account's bucket, retries later |
| outage, timeout, 5xx | `TransientError` | retries with backoff |
| anything else (bad request, not found, refused) | `PermanentError` | stops, records the reason |

A send that may have reached the platform without an answer returns
`ExecutionResult(status="unknown")`, never a guess.

## 5. The twin

Every connector ships a twin (`twin.py`, or `mos.connectors.simulated` for shared ones): an
`httpx.MockTransport` (or a small fake service) that answers with the documented response
shapes, including its errors. Unit tests, the conformance kit and the end-to-end runs use
the twin, so nothing reaches the platform. Record real answers as fixtures only from a
test account, with every personal value replaced.

## 6. The conformance kit

`tests/connector_conformance.py` holds the checks every connector passes:

- `check_profile` — the profile against the registries and the docs rule;
- `check_sync` — the raw answer kept, observations in the window, money and counts whole,
  value and status agree, entity references within the store's limits;
- `check_execute` — per capability: `check_publish`, `check_site`, `check_email`,
  `check_whatsapp`, `check_ads`, `check_sitemap_submit`, or, for plain actions, the same
  key making the same object and the result verified.

Run it from the connector's test with the twin (`tests/test_connector_template.py` shows
how). A connector is done when its own tests and the kit pass, its README lists the docs
with the date, and it is added to `mos.connectors.registry`.

## 7. Checklist for the PR

- [ ] Docs read and listed (profile and README, with the date); open questions written down
- [ ] `simulated=False`, profile limits from the docs
- [ ] Twin with the documented shapes and errors; no test reaches the platform
- [ ] Conformance kit and the connector's tests pass
- [ ] New action types in the gateway catalogue, AUTONOMY_POLICY.md and the matrix tests
- [ ] Sign-in scopes are the fewest that work; tokens never logged
- [ ] Registered in `mos.connectors.registry`; INTEGRATION_MATRIX.md updated
