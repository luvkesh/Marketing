# System Architecture

Status: Phase 0 draft v0.1. Diagrams: `diagrams/01-system-architecture.md`.

## 1. Architectural style

**Modular monolith + durable workflow engine + independently scalable workers.** One backend codebase (Python/FastAPI) split into bounded-context modules with enforced import boundaries; long-running and external work runs as Temporal workflows/activities in separate worker processes. No microservices until a module has a proven independent scaling or ownership need (ADR-002).

## 2. The seven layers mapped to modules

| PRD layer | Backend modules (`apps/api/src/mos/<module>`) | Notes |
|---|---|---|
| Business Intelligence | `tenancy`, `brand`, `catalog`, `audience`, `knowledge`, `objectives` | Source of truth for company facts |
| AI Workforce | `agents` (definitions, prompts, schemas, evals) | Agents are versioned config + code templates |
| Orchestration | `orchestration` (Temporal workflows), `tasks`, `model_gateway` | CMO planner lives here |
| Execution | `content`, `assets`, `publishing`, `website`, `ads`, `community`, `email` | All external writes go through `action_gateway` |
| Measurement | `measurement` (ingestion, KPI engine, attribution) | Independent: agents read, never write metrics |
| Optimization | `experiments`, `decisioning`, `learning` | Consumes measurement only |
| Governance | `action_gateway`, `policy`, `budget`, `audit`, `autonomy`, `iam` | Deterministic; no LLM in the decision path |

Cross-cutting: `integrations` (connector SDK + per-platform connectors), `cost`, `notifications`, `search`.

## 3. Runtime components

```
Browser (Next.js app) ──HTTPS──> API (FastAPI, stateless, N replicas)
                                   │  ├─ Postgres (primary + read replica, RLS, pgvector)
                                   │  ├─ Redis (cache, rate limits, pause flags, SSE fan-out)
                                   │  ├─ Object storage (S3-compatible; assets, exports)
                                   │  └─ Temporal (workflow history)
Temporal workers:
  - orchestration-worker   (CMO planning, task graphs, approvals; deterministic workflow code)
  - agent-worker           (LLM activities via model gateway; CPU light, IO heavy)
  - media-worker           (image/video/audio generation + ffmpeg/imagemagick processing; GPU optional)
  - connector-worker       (platform API calls; per-provider rate-limit queues)
  - measurement-worker     (sync runs, KPI materialization, reconciliation)
Webhook ingress            (signature verification → inbox table → workflow signal)
Scheduler                  (Temporal schedules; no cron in app servers)
```

## 4. Key flows

1. **Command path**: UI → API → validates + RBAC → writes intent row → starts/signals Temporal workflow → returns 202 with workflow id. UI follows progress via SSE.
2. **Agent call**: workflow → `agent-worker` activity → builds context from allowed memory scopes → model gateway → JSON output → schema validation → persisted as `agent_execution` → next node.
3. **External action**: any activity wanting to publish/spend/modify → `ActionRequest` → Action Gateway (pause check → RBAC/delegation → autonomy level → policy rules → budget reservation → idempotency) → `allow | needs_approval | deny` → connector executes with vault-held credential → verification → audit.
4. **Measurement**: scheduled sync per data source → raw payload stored (object storage, immutable) → normalized `metric_observation` rows → KPI engine computes `metric_calculation` with provenance → dashboards and decision engine read only these tables.

## 5. Data architecture
- PostgreSQL 16+: OLTP + analytics initially. Partition `metric_observation`, `audit_event`, `model_usage` by month.
- pgvector for knowledge retrieval; embeddings tagged with model + dimension so re-embedding is possible.
- Warehouse (ClickHouse/BigQuery) deferred until metric volume > ~500M rows or query p95 degrades (ADR-008).
- Money: integer minor units + ISO currency; FX snapshots table; never floats.
- IDs: UUIDv7. Time: `timestamptz` in UTC; tenant/brand timezone stored for scheduling.

## 6. Tenant isolation (defense in depth)
1. Auth token carries `org_id`; API sets `SET LOCAL app.org_id` per transaction.
2. RLS policies on every tenant table (`organization_id = current_setting('app.org_id')::uuid`).
3. Repository layer requires an `OrgContext` object; no unscoped queries compile (lint rule).
4. Vector search filtered by org + brand before similarity.
5. Object storage keys prefixed `org/<id>/`; signed URLs only.
6. Temporal namespaces shared, but every workflow input carries org id and activities re-assert it.
7. Automated cross-tenant test suite (TESTING_STRATEGY.md §4).

## 7. AI model gateway
Single internal interface `generate(task_type, messages, schema, constraints) -> Result` with:
routing table (task type → ordered provider/model list), structured output enforcement, retries + fallback, per-org quotas, cost ledger, prompt/response logging with PII redaction, eval harness hooks. Providers are plugins (Anthropic, OpenAI, Google, open-weight via vLLM, image/video vendors). See ADR-005.

## 8. Integration architecture
Connector SDK interface (INTEGRATION_MATRIX.md §2): `authenticate, verify_connection, discover_capabilities, sync(resource, window), execute(action), handle_webhook, reconcile, refresh_token`. Each connector declares a capability profile version. Simulated connectors exist for tests and demo realm and are labelled `simulated=true` everywhere in UI and data.

## 9. Observability
OpenTelemetry traces across API → Temporal → activities → provider calls; trace id stored on `agent_execution`, `action_request`, `publishing_attempt`. Metrics: Prometheus-compatible. Logs: structured JSON, PII-scrubbed. Product-level "activity feed" is built from domain events, not logs.

## 10. Frontend
Next.js (App Router) + TypeScript + Tailwind + Radix-based component library (`packages/ui`). Typed API client generated from OpenAPI. Server components for read-heavy pages, client components for builders. Real-time via SSE.

## 11. Repository structure (monorepo)
```
/apps
  /web                 Next.js app
  /api                 FastAPI app + domain modules (src/mos/...)
  /workers             Temporal worker entrypoints (share code with api)
/packages
  /ui                  design system components + tokens
  /api-client          generated TS client
  /schemas             JSON Schemas: agent I/O, events, KPI definitions
/connectors            one package per platform (python), + simulated/
/agents                agent definitions (yaml), prompts, eval datasets
/infra                 docker, compose, terraform, helm
/docs                  these Phase 0 docs + ADRs
/tests                 cross-module e2e, isolation, chaos
CLAUDE.md  PROJECT_STATUS.md
```

## 12. Major architectural dependencies (exit criterion)
1. Tenancy + RLS + IAM → everything.
2. Action Gateway + audit + pause → any external write (P5+), any spend (P7).
3. Measurement service + KPI registry → any optimization (P8) and any report.
4. Model gateway + agent framework → research, creative, QA.
5. Connector SDK + capability profiles → publishing, ads, analytics ingest.
6. Master content + asset library → channel adaptation.
7. Budget ledger → paid media.
