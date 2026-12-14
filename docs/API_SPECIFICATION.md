# API Specification (contract outline)

Status: Phase 0 draft v0.1. The OpenAPI 3.1 file is generated from FastAPI models in Phase 1; this doc fixes conventions and resource surface so frontend and backend can build in parallel.

## 1. Conventions
- Base: `/api/v1`. JSON. Auth: OIDC access token (Bearer). Tenant via path: `/orgs/{orgId}/brands/{brandId}/...`; token membership is checked against path.
- Commands that trigger workflows return `202 Accepted` + `{workflowId, statusUrl}`.
- Writes accept `Idempotency-Key` header (required for POSTs that create external effects).
- Pagination: cursor (`?cursor=&limit=`), max 200.
- Errors: RFC 9457 problem+json with `code` (e.g. `policy_denied`, `budget_exceeded`, `paused`, `approval_required`, `validation_failed`, `insufficient_data`).
- MFA step-up (built, 1.2.8): a sensitive change made without a recent second factor answers 401 `insufficient_user_authentication` with `WWW-Authenticate: Bearer error="insufficient_user_authentication", error_description=…, [acr_values=…,] max_age="300"` (RFC 9470) and the same `max_age`, `acr_values` and the `action` in the problem `detail`. Sensitive: raising a model spend limit, a new policy version, `PATCH /orgs/{o}/members/{id}` granting owner, admin or approver, raising autonomy (SECURITY_AND_GOVERNANCE.md §2).
- Concurrency: `ETag`/`If-Match` on versioned resources.
- Every numeric metric in responses uses the **MetricValue** envelope (below). No bare numbers for KPIs.
- Real-time: `GET /orgs/{orgId}/events/stream` (SSE) for activity feed, workflow progress, approvals.

### MetricValue
```json
{
  "kpi": "ctr", "kpiVersion": 2,
  "value": 1.84, "unit": "percent",
  "status": "ok",                    // ok | unavailable | insufficient_data | stale
  "classification": "calculated",    // measured | calculated | estimated | forecast | proxy | unavailable
  "period": {"start": "2026-11-01", "end": "2026-11-30", "tz": "Asia/Kolkata"},
  "sources": [{"dataSource": "meta_ads", "lastSyncAt": "...", "freshness": "fresh"}],
  "calculationId": "...", "confidence": "high", "limitations": ["platform-reported attribution"],
  "realm": "live"
}
```

## 2. Resource surface
| Area | Endpoints (abbrev.) |
|---|---|
| Identity | `GET /me`, `GET/POST /orgs`, `GET/POST/PATCH /orgs/{o}/members`, `GET /orgs/{o}/roles` |
| Brands | `CRUD /orgs/{o}/brands` |
| Company & brand | `GET/PUT /brands/{b}/profile`, `GET/POST /brands/{b}/guidelines` (versioned), `POST /brands/{b}/guidelines/proposals:generate`, `POST .../proposals/{id}:confirm|reject` |
| Catalog | `CRUD /brands/{b}/products`, `CRUD /markets`, `CRUD /competitors`, `CRUD /audiences` |
| Claims | `CRUD /brands/{b}/claims` with evidence |
| Knowledge | `POST /brands/{b}/knowledge/documents` (presigned upload), `POST …/documents/{id}/complete` (202, then verify), `GET …/documents/{id}/download` (attachment URL), `GET /knowledge/search?q=&mode=hybrid|keyword|semantic&limit=` (brand-scoped, reciprocal rank fusion); facts: `GET /facts`, `PUT/DELETE /facts/{key}` (confirm/retract, `facts.confirm`), `POST /facts/{key}/proposals`, `POST /facts/proposals/{id}/decision`, `GET /facts/{key}/history` |
| Objectives | `CRUD /brands/{b}/objectives`, `PUT /brands/{b}/objectives/weights` (raw values → server returns normalized), `CRUD /kpi-targets` |
| KPI registry | Built: `GET /brands/{b}/kpis` (current version of each KPI with formula, input metric keys and units, decimals, classification, notes). Planned: `GET /kpis/{key}/versions` |
| Measurement | `GET/POST /brands/{b}/measurement/sources` (manual or simulated upload sources; `data.manage`; each source carries `last_synced_at`, `freshness` fresh/stale/never_synced/no_sla and `stale_since`, also in `explain`), `POST …/sources/{id}/sync-runs` (idempotent metric upload: 201 new, 200 replay; raw body kept write-once with SHA-256), `GET …/sources/{id}/sync-runs`, `GET …/sync-runs/{run}/observations`, `POST /brands/{b}/measurement/calculations` → MetricValue (stored, with `calculation_id`, `data_realm`, `provisional`), `GET …/calculations/{id}/explain` (formula, observations, runs with raw hash, sources). Planned: `GET /brands/{b}/metrics?kpi=&scope=&period=` for dashboards |
| Strategy & campaigns | `GET/POST /strategy`, `CRUD /campaigns`, `POST /campaigns/{id}:plan` |
| Research | `GET /research/findings`, `GET /opportunities`, `POST /research:run` |
| Calendar | `GET /calendar?view=month&from=`, `CRUD /calendar/entries`, `GET /calendar/entries/{id}/history` |
| Content & assets | `CRUD /master-content`, `POST /master-content/{id}/adaptations:generate`, `CRUD /assets`, `POST /assets:upload-url`, `GET /assets/{id}/versions` |
| QA | `GET /qa/reviews?subject=`, `POST /qa/reviews/{id}:override` (role-gated) |
| Integrations | Built: `GET /orgs/{o}/connectors` (capability profiles; `connectable` is false until a platform's sign-in flow exists), `GET/POST /orgs/{o}/brands/{b}/integrations` (connect = gateway action `integration.connect`, `integrations.manage`; connecting a connected account returns it), `POST …/integrations/{id}/revoke` (gateway action `integration.revoke`). `POST …/integrations/{id}/sync` (`data.manage`; body `resource`, `window_start`, `window_end`; each connector caps the window) pulls the window into the account's measurement source: 201 new run, 200 replay of the same window and payload; unchanged values are skipped and changed values supersede; 429 with `retry_after_seconds` when the platform or our shared limiter says wait; 409 `integration_expired` marks the account expired; 502 `connector_output_invalid` stores nothing. A gateway refusal is returned as 403/409 `action_not_allowed` with the reasons, and the decision is kept. Planned: OAuth start/callback per platform (2.5.3) |
| Publishing | `GET /channel-accounts`, `GET /publications`, `POST /publications/{id}:retry|cancel` |
| Website | `GET /sites`, `POST /sites/{id}/changes` (draft), `POST /changes/{id}:preview|stage|publish|rollback` |
| Ads | `GET /ad-accounts`, `GET /ad-campaigns`, `GET /hero-candidates`, `POST /ad-proposals/{id}:approve` |
| Budgets | `CRUD /budgets`, `GET /budgets/{id}/ledger` |
| Community | `GET /inbox`, `POST /inbox/{id}:reply|escalate|dismiss` |
| Experiments | `CRUD /experiments`, `GET /learning-records` |
| Workforce | Built (P2, 2.3.6), per brand, read-only for members who can see the brand: `GET /orgs/{o}/brands/{b}/agents?days=` (the AI CMO's agents and every department D1–D12 with its agents: current and latest version, status, role, runtime, and the brand's activity over `days`, 1–90, default 30: executions, per status, spend in exact nanos per currency, last run), `GET /orgs/{o}/brands/{b}/agents/{agent_id}?days=&status=&limit=` (every version's definition incl. instructions, fingerprint and eval standing `passed`/`failed`/`outdated`/`exempt`/`missing`/`not_required`; the eval set's size; activity; the latest executions, newest first, with their workflow run and task). Planned: `PATCH /agents/{key}/configuration` (per-organization settings; definitions stay reviewed code, ADR-020) |
| Workflows | `GET /workflows`, `GET /workflows/{id}` (DAG + states), `POST /workflows/{id}:pause|resume|cancel`. Built in P2 (2.2.6): `GET /orgs/{o}/brands/{b}/workflows?status=active|held|ended|all&limit=` (`brand.read`; newest first, with task counts per state), `GET /orgs/{o}/brands/{b}/workflows/{id}` (the run, its tasks by depth with `depends_on` ids, each task's agent executions, spend per currency in nanos and last status, the run's total spend, `can_pause`, `can_resume`), `POST …/workflows/{id}/pause` (`governance.manage`; `reason` of 3+ characters, optional `expected_version`) and `POST …/workflows/{id}/resume` (optional `reason` and `expected_version`). A move the state machine refuses is 409 `workflow_transition_refused` with `detail.state` and `detail.why`; a version that changed is 409 `concurrent_change`; a run of another brand is 404. `GET /orgs/{o}/brands/{b}/workflows/events?run_id=` (`brand.read`) streams server-sent events: a `change` event with `{type, run, entity, entity_id, state}` for each workflow, task or agent event of the brand (or of that run), never the event's data; comments every `MOS_EVENTS_HEARTBEAT_SECONDS`; the connection ends after `MOS_EVENTS_STREAM_SECONDS` and the browser reconnects with `Last-Event-ID` (the Redis stream entry id) to continue. Cancel is not built yet |
| Governance | Built: `GET /orgs/{o}/governance/action-types` (catalogue), `GET/POST /orgs/{o}/governance/pauses` (`governance.manage` to activate; activating an active pause returns it), `POST …/pauses/{id}/release` (`governance.manage` and MFA step-up `governance.pause_release`, checked once the release is otherwise valid; activating never needs step-up), `POST /orgs/{o}/governance/pauses/break-glass` (any member; body `reason`; pauses the whole organization after MFA step-up `governance.break_glass`, 201, or 200 with the active organization pause; audited as `governance.break_glass`), `GET /orgs/{o}/governance/autonomy` (current settings, default L1), `GET/PUT /orgs/{o}/governance/policies` (current rule set, version history and `can_change`; `PUT` with `governance.manage` and access to every brand adds a version, which needs MFA step-up, or returns the current one unchanged; optional `expected_version`, the version the rules were edited from or 0 for none, gives 409 `concurrent_change` with `current_version` if another version was saved since), `GET /orgs/{o}/brands/{b}/action-requests?decision=` (gateway decisions with reasons), `GET /orgs/{o}/brands/{b}/approvals?status=` (with the content to approve; overdue shows as expired), `POST /orgs/{o}/brands/{b}/approvals/{id}/decision` (`approve`/`reject` with a comment; `approvals.decide`, not the requester; repeating the same decision returns it), `GET /audit`. `POST /orgs/{o}/governance/autonomy/preview` (`autonomy.manage`: body `level` and optional `brand_id`, `department`, `channel`, `action_type`; returns `current_level`, `raises`, `changes` with before/after level and behaviour and `unlocks`, and `preview_hash`; changes nothing), `PUT /orgs/{o}/governance/autonomy` (same body plus `reason` and, when it raises any effective level, the `preview_hash`: 409 `acknowledgement_required` or `preview_outdated` otherwise, and MFA step-up; returns `setting`, `changed`, `preview`; built in P2, 2.4.3) |
| Cost | Built: `GET /orgs/{o}/model-quotas` (`analytics.read`: daily and monthly model spend limit, `source` default or organization, `used_nanos` since the UTC period start, `exceeded`, `resets_at`), `PUT /orgs/{o}/model-quotas/{day|month}` (`budget.manage`, organization-wide members only; body `limit_minor` in US cents, 0 turns model calls off, `reason`; append-only history, audited; raising a limit needs MFA step-up). `GET /orgs/{o}/costs?start=&end=&group_by=&brand_id=` (`analytics.read`, built in P2, 2.7.1): model spend from the `model_usage` ledger for UTC days `start`..`end` inclusive (at most 366 days, else 422 `invalid_period`), `group_by` one of department (default), agent, workflow, task_type, model, brand, requester, day. Returns `totals` (one per currency) and `lines` (`key`, null meaning unattributed; `currency`, `cost_nanos`, `attempts`, `generations`, `input_tokens`, `output_tokens`), classification `measured`, source `model_usage`. Members limited to brands see only their brands' calls (`limited_to_brands`); another brand's `brand_id` is 404. Planned: campaign grouping (P5) and non-model costs |
| Admin (platform) | `/admin/providers`, `/admin/tenants`, `/admin/incidents` (separate auth audience) |

## 3. Internal contracts
- **ActionRequest** (`packages/schemas/action_request.v1.json`): `{orgId, brandId, requester:{type,id}, actionType, target, payload, estimatedCost?, idempotencyKey, workflowId, taskId}` → **ActionDecision** `{decision: allow|needs_approval|deny, reasons[], reservationId?, approvalId?, policyVersion}`.
- **Domain events** (outbox → Redis stream/SSE): `{eventType, version, orgId, brandId, entity, entityId, occurredAt, actor, data}`. Catalogue in `packages/schemas/events/`. Built (P2): the `outbox_event` table, written with each change; events so far (version 1): `workflow.created`, `workflow.state_changed`, `task.created`, `task.state_changed`, `governance.approval.requested`, `governance.approval.decided`, `integration.connected`, `integration.revoked`, `integration.expired`, `measurement.source.stale`, `measurement.source.resolved`, `agent.execution_finished`. The outbox relay (`python -m mos.cli outbox-relay`) appends each event to its organization's Redis stream `mos:events:<org id>` (fields `id` and `event`, the envelope above as JSON with the event `id`; about 10,000 entries kept per organization). Delivery is at least once and order between events is not guaranteed, so readers deduplicate on `id`. Next: SSE to the browser and the schema catalogue.
- **Connector interface**: see INTEGRATION_MATRIX.md §2.
- **Agent I/O**: JSON Schemas per agent version in `packages/schemas/agents/`.

## 4. Versioning
URI major version; additive changes non-breaking; breaking changes need ADR + deprecation window of 2 releases. Contract tests (Schemathesis + generated client compile) in CI.
