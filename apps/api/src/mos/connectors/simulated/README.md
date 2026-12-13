# Simulated social connector (`simulated_social`)

Backlog 2.5.2. A stand-in platform for demos, onboarding and tests. It makes **no network
calls** and has no official documentation to cite; every real connector's README instead
lists the official documentation it was built from and the date it was read (CLAUDE.md
constraint 14).

- **Realm**: serves only `demo` accounts. Any other realm is refused, so its numbers can
  never be stored as live data.
- **Sync** (`daily_metrics`): one row per day with impressions, reach, engagements, clicks,
  spend, sessions, engaged and eligible sessions, conversions and attributed revenue. Money
  is INR paise. Values come from a hash of the account and date, so the same window always
  returns the same payload. About one day in thirty withholds conversions and revenue
  (`withheld`, never 0). Observations are parsed from the raw payload.
- **Execute**: `content.publish`, `content.edit_published`, `content.delete`,
  `community.reply`, `ads.pause`. The platform id is derived from the idempotency key, so a
  retry returns the same id; `verify_execution` confirms it.
- **Failure injection**: an account reference ending in `:rate_limited` or `:auth_expired`
  makes sync raise that error; an action payload with `"simulate": "fail" | "unknown" |
  "rate_limited"` makes execute fail, return an unknown outcome, or raise.
