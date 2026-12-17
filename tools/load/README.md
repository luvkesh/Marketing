# Load test harness (backlog 9.5.1)

`mos_load.py` seeds organizations of demo data through the public API, drives the
Studio's read routes, and reports p50 and p95 per route against the 400 ms p95 target.
A route with no successful sample shows `unavailable` and fails; it is never reported as
0 ms. The exit code is 1 if any route has errors or a p95 over the target.

## Profiles

| Profile | Orgs | Days of daily observations | Passes over the reads | Concurrency | Where |
|---|---|---|---|---|---|
| `ci` | 3 | 14 (2 metrics) | 3 | 1 | every CI run, in process: `apps/api/tests/test_load_profile.py` (integration job, about 10 s) |
| `full` | 500 | 90 (5 metrics) | 20 | 50 | staging, by hand |

The CI profile is a regression guard, not a capacity figure. Its app runs in the test
process with no network, one request at a time, so each sample is just that route's time.

## Running on staging

The run needs the staging stack (OD-06 sign-in provider and AWS, P9 exit) and one account
that owns every seeded organization:

```sh
MOS_LOAD_TOKEN=<bearer token of the load account> \
  uv run --project apps/api python tools/load/mos_load.py \
  --base-url https://<staging api host> --profile full
```

`--orgs N` overrides the number of organizations. Seeded organizations are named
`load-<run>-<n>` and hold only demo-realm data (simulated measurement sources). Delete
them through the organization deletion flow when the run is finished. Record the printed
table in PROJECT_STATUS.md under the P9 exit.

## Not built yet

- The mix covers reads and manual sync uploads, which happen during seeding. Publishing
  and connector syncs need the worker pools and the platform twins on staging. The target
  mix (50k posts and 10M observations a month across 500 organizations) is still to be
  scripted.
- The harness does not create sign-in tokens. On staging they come from the login
  provider.
- The API limits requests per signed-in subject (`MOS_API_RATE_LIMIT_PER_MINUTE`, 600 by
  default). The harness drives every organization with one token, so for the full profile
  start the API with `MOS_API_RATE_LIMIT_PER_MINUTE=0`, or the run measures 429s.
