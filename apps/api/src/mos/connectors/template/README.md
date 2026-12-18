# Connector template (`template`)

Backlog 9.7.1. The starting point for a new platform connector; see
[docs/CONNECTOR_SDK.md](../../../../../../docs/CONNECTOR_SDK.md). Start a new one with:

```
cd apps/api && uv run python -m mos.cli connector-new <platform>
```

It is not a real platform and is never registered. It reads daily sessions from an
imaginary API (`https://api.template.invalid/v1`) whose answers come from its twin
(`twin.py`), and passes the conformance kit (`tests/test_connector_template.py`).

## Official documentation (read YYYY-MM-DD)

A real connector lists here every official page it was built from, with the day it was
read, and the same links on its profile (`docs`, `docs_reviewed_on`). Quote the lines that
set limits, delays and error codes. Never invent an endpoint (CLAUDE.md rule 14).

- (none: the template platform does not exist)

## What it does

- **Verify**: `GET /accounts/<ref>` with the account's short-lived access token.
- **Sync** (`daily_traffic`, at most 90 days per call):
  `GET /accounts/<ref>/daily?start=&end=`; the answer is stored unchanged; each listed day
  becomes a `sessions` observation; a day marked not processed (`null`) is `missing`, never
  zero; a day left out gives no observation.
- **Errors**: 401 → `AuthExpiredError`, 429 → `RateLimitedError` (Retry-After), 5xx and
  network errors → `TransientError`, other 4xx → `PermanentError`.
- **Actions**: none; `execute` refuses.
