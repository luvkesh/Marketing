# Deployment Architecture

Status: Phase 0 draft v0.1. **Cloud decided (OD-09): AWS, on Aertrip's existing AWS estate.** The design stays portable (containers, Postgres, S3 API, Terraform) so the product can move to its own account. Recommended: a dedicated AWS account, or at minimum a dedicated VPC, IAM roles and KMS keys, inside Aertrip's AWS Organization. Never share databases, buckets or IAM roles with Aertrip's own production systems.

## 1. Environments
| Env | Purpose | Data |
|---|---|---|
| local | docker compose | synthetic |
| ci | ephemeral per PR | synthetic |
| staging | pre-prod, live sandbox integrations | synthetic + test platform accounts |
| production | customers | live + demo realm (separated) |

## 2. Production topology (initial, single region)
- **Compute**: Docker containers on ECS (Fargate, or the EC2 capacity Aertrip already runs); EKS later if needed — ADR-009 recommends managed containers in P1–P6, K8s when worker fleet diversity grows (GPU media workers).
- Services: `web` (Next.js), `api`, `webhook-ingress`, worker deployments (`orchestration`, `agent`, `media`, `connector`, `measurement`) autoscaled on Temporal task-queue backlog. Built so far (P2, ADR-019): the `orchestration`, `connectors` and `agents` pools, run from the API image with `python -m mos.cli worker --pool <pool>`, and the outbox relay (`python -m mos.cli outbox-relay`, its own database login from `db-bootstrap --role relay` with `MOS_RELAY_DB_PASSWORD`, set as `MOS_RELAY_DATABASE_URL`); their staging ECS services (`orchestration`, `connectors`, `agents`, `relay`) are in `infra/terraform/staging` and reach Temporal Cloud with an API key over TLS (OD-09); the deploy's migrate task also creates every login role and runs `schedules-bootstrap`.
- **Postgres**: RDS for PostgreSQL / Aurora, Multi-AZ, PITR, read replica for analytics pages. pgvector enabled.
- **Redis**: managed, Multi-AZ.
- **Temporal**: Temporal Cloud (recommended to avoid operating Cassandra/ES) or self-hosted on Postgres for small scale (OD-09).
- **Object storage**: S3-compatible, versioning on, Object Lock bucket for audit anchors.
- **Secrets**: cloud KMS + secrets manager (or HashiCorp Vault); per-tenant data keys.
- **Edge**: CDN + WAF; rate limiting at edge and app.
- **Egress**: NAT with static IPs (some platforms/customers allowlist IPs); outbound proxy for research crawlers isolated from internal network.

## 3. CI/CD
GitHub Actions: build → test → scan → SBOM → sign image → deploy staging (auto) → smoke → deploy prod (manual approval, progressive rollout). DB migrations: expand/contract pattern, run as a separate job before app rollout; no destructive migration without a two-release window.

**Pages open across a deploy (2026-12-22).** Next.js gives each form action an id made with a key it creates per build, so a page opened before a deploy used to fail its next save ("Failed to find Server Action", the generic error card). The web image takes a fixed key as a build secret (`apps/web/Dockerfile`, GitHub secret `NEXT_SERVER_ACTIONS_ENCRYPTION_KEY`: 32 random bytes in base64, `openssl rand -base64 32`), which keeps those ids the same on every deploy. Without the secret each build makes its own key, as before. Either way, `ActionForm` catches the error, reloads the page and puts back what was typed (`lib/form-resume.ts`, kept by the web server in a sealed cookie). Changing the key once makes pages open at that deploy reload once.

## 4. Configuration & flags
12-factor env config; feature flags (OpenFeature with a self-hosted provider) per org for phased exposure and per-connector kill switches.

## 5. Observability & on-call
OTel collector → traces/metrics/logs backend (Grafana stack or vendor). SLOs: API availability, publish success, sync freshness, gateway latency. Alerts paged for: pause path failure, budget discrepancy, publish failure spike, sync stale, provider outage, audit chain verify failure.

**What the API emits today (P1, `mos/core/observability.py`):**
- Traces: one server span per request (named by route template, health checks excluded) and one client span per SQL statement in the same trace. Exported over OTLP/HTTP when `MOS_OTEL_EXPORTER_OTLP_ENDPOINT` is set; on AWS, run the ADOT collector as a sidecar (`http://localhost:4318`) and forward to X-Ray or the chosen backend. Sampling: `MOS_OTEL_SAMPLE_RATIO` (parent-based).
- Logs: JSON lines on stdout outside local (`MOS_LOG_FORMAT`, `MOS_LOG_LEVEL`), each with `trace_id`, `span_id`, `request_id` and `organization_id` when known; one `mos.access` line per request with method, route template, status and duration.
- Request ids: an incoming `X-Request-ID` (1–64 of `A-Za-z0-9._-`) is kept, otherwise one is generated; it is returned on every response.
- Errors: unhandled exceptions are logged with their stack and recorded on the span; the caller gets problem+json `internal_error` with the trace and request ids, never the exception text.
- Privacy: query strings are dropped from spans; SQL spans carry statements with placeholders, never bound values; no bodies, headers or emails are recorded.
- Not yet: metrics, web (Next.js) traces and trace propagation from web to API, worker traces (with Temporal in P2).

## 6. DR
RPO 15 min (PITR), RTO 4 h. Cross-region snapshot copies daily. Runbooks in `/docs/runbooks`. Temporal history backup per provider guidance.

### Restore drill (backlog 9.5.2; checks built 2026-12-17, the staging run waits on AWS access)
The drill restores the database to a point in time into a scratch instance and proves nothing recorded before a snapshot was lost or changed. Commands from the AWS docs (read 2026-12-17): [restore-db-instance-to-point-in-time](https://docs.aws.amazon.com/cli/latest/reference/rds/restore-db-instance-to-point-in-time.html), [restoring to a specified time](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_PIT.html).

1. Snapshot the live database (read only), as the schema owner and the auditor role: `MOS_MIGRATION_DATABASE_URL=… MOS_AUDITOR_DATABASE_URL=… python -m mos.cli restore-snapshot --out snap.json`. It records the migration revision, each organization's audit chain head (seq, hash, time) and its row count per tenant table.
2. Note the time and start the restore into a scratch instance in the staging account, for example `aws rds restore-db-instance-to-point-in-time --source-db-instance-identifier <staging db> --target-db-instance-identifier mos-drill-<date> --use-latest-restorable-time` (or `--restore-time <UTC time>` after the snapshot), with the staging subnet group and security group. Object storage: uploads are versioned (`aws_s3_bucket_versioning`), so objects are restored by version; the drill reads back a sample of stored keys from the restored rows.
3. When the instance is available, verify it against the snapshot: `MOS_MIGRATION_DATABASE_URL=<scratch> MOS_AUDITOR_DATABASE_URL=<scratch> python -m mos.cli restore-verify --snapshot snap.json --restore-started-at <time of step 2>`. It exits 1 unless the revision matches, every audit chain in the snapshot is intact and holds the snapshot's head with the same hash, no table has fewer rows for an organization than at the snapshot, the data loss window (RPO) is within 15 minutes and the restore (RTO) within 4 hours; it prints both measured.
4. Record the JSON result in PROJECT_STATUS.md (P9 exit 4) and delete the scratch instance.

Locally the same checks run against a `pg_dump`/`pg_restore` copy (`tools/drill/README.md`); `tests/test_restore_drill.py` covers what each check catches. Row counts set the tenant per organization because row-level security is forced for the schema owner too, so a full drill reads each organization's tables in turn.

## 7. Data residency (later)
Region-per-tenant via separate deployment cells (P9); cell router by org. Design now: no cross-org joins in code paths, org id in every key → cells become feasible.
