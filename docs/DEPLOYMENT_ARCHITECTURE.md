# Deployment Architecture

Status: Phase 0 draft v0.1. Cloud provider is OD-09; design stays cloud-portable (containers, Postgres, S3 API, Terraform).

## 1. Environments
| Env | Purpose | Data |
|---|---|---|
| local | docker compose | synthetic |
| ci | ephemeral per PR | synthetic |
| staging | pre-prod, live sandbox integrations | synthetic + test platform accounts |
| production | customers | live + demo realm (separated) |

## 2. Production topology (initial, single region)
- **Kubernetes** (EKS/GKE/AKS) or, for lower ops at start, a managed container service (ECS Fargate / Cloud Run) — ADR-009 recommends managed containers in P1–P6, K8s when worker fleet diversity grows (GPU media workers).
- Services: `web` (Next.js), `api`, `webhook-ingress`, worker deployments (`orchestration`, `agent`, `media`, `connector`, `measurement`) autoscaled on Temporal task-queue backlog.
- **Postgres**: managed (RDS/Cloud SQL/Aurora), Multi-AZ, PITR, read replica for analytics pages. pgvector enabled.
- **Redis**: managed, Multi-AZ.
- **Temporal**: Temporal Cloud (recommended to avoid operating Cassandra/ES) or self-hosted on Postgres for small scale (OD-09).
- **Object storage**: S3-compatible, versioning on, Object Lock bucket for audit anchors.
- **Secrets**: cloud KMS + secrets manager (or HashiCorp Vault); per-tenant data keys.
- **Edge**: CDN + WAF; rate limiting at edge and app.
- **Egress**: NAT with static IPs (some platforms/customers allowlist IPs); outbound proxy for research crawlers isolated from internal network.

## 3. CI/CD
GitHub Actions: build → test → scan → SBOM → sign image → deploy staging (auto) → smoke → deploy prod (manual approval, progressive rollout). DB migrations: expand/contract pattern, run as a separate job before app rollout; no destructive migration without a two-release window.

## 4. Configuration & flags
12-factor env config; feature flags (OpenFeature with a self-hosted provider) per org for phased exposure and per-connector kill switches.

## 5. Observability & on-call
OTel collector → traces/metrics/logs backend (Grafana stack or vendor). SLOs: API availability, publish success, sync freshness, gateway latency. Alerts paged for: pause path failure, budget discrepancy, publish failure spike, sync stale, provider outage, audit chain verify failure.

## 6. DR
RPO 15 min (PITR), RTO 4 h. Cross-region snapshot copies daily. Runbooks in `/docs/runbooks`. Temporal history backup per provider guidance.

## 7. Data residency (later)
Region-per-tenant via separate deployment cells (P9); cell router by org. Design now: no cross-org joins in code paths, org id in every key → cells become feasible.
