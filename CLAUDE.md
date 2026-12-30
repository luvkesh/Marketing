# CLAUDE.md — AI Marketing & Growth OS

Persistent instructions for every development session. Read this file, PROJECT_STATUS.md and the relevant design doc before changing code.

## Project context
Multi-tenant SaaS acting as an AI marketing department. Companies set objectives, budgets, policies and autonomy; AI agents plan, create, publish, advertise, measure and optimize inside deterministic guardrails. Product spec: `docs/PRODUCT_REQUIREMENTS.md`. Build phases: `docs/DEVELOPMENT_ROADMAP.md`. Do work in phase order; do not start a phase before the previous phase's exit criteria pass.

## Working model
AI writes the code and one human reviews and merges. Keep each PR small and reviewable in under 30 minutes, with a clear description of what changed, how it was tested and what is not done. CI must catch what a single reviewer can miss, so never weaken tests or gates to get green. Aertrip is the first customer tenant: no Aertrip-specific code, configuration only.

## Non-negotiable constraints
1. **Tenant isolation**: every tenant table has `organization_id` and an RLS policy. All data access goes through repositories that require `OrgContext`. Never write an unscoped query. Add isolation tests for every new endpoint or repository method.
2. **Action Gateway**: any external side effect (publish, reply, email, ads, budget, website change, integration connect/revoke) must be an `ActionRequest` evaluated by `action_gateway`. Never call a connector's `execute` from anywhere else.
3. **No LLM in governance decisions**: pause, permissions, autonomy, policy, budget checks are deterministic code.
4. **Agents have no credentials and no write tools** with side effects. Agent tools are read-only and whitelisted per agent definition.
5. **Measurement independence**: only `measurement` writes `metric_observation`/`metric_calculation`. KPIs are computed in code/SQL from the versioned registry. Never compute KPIs with a model.
6. **Missing ≠ zero**. Zero denominators and missing inputs give `unavailable` with a reason.
7. **Every number has provenance and a classification** (measured, calculated, estimated, forecast, proxy, unavailable). API responses use the `MetricValue` envelope.
8. **Demo/simulated data** uses `data_realm='demo'`, is badged in the UI, and never mixes into live aggregates.
9. **Published means verified** by the platform response or reconciliation.
10. **Idempotency keys** on every external action; unique indexes enforce them.
11. **Money** is integer minor units plus an ISO currency. Never floats.
12. **Creator ≠ final reviewer**, enforced by the workflow engine. One exception (ADR-030, owner 2026-12-21): a person may approve their own request or content only when no other active member who can see the brand may approve it, only with an explicit tick, and it is recorded as self-approved. Agents never get the exception. For content (briefs, main versions, posts) ADR-047 (owner 2026-12-30) widens it: a Super Admin, or a role with `content.approve` when the business has not turned on "Always ask a second person", may approve their own, with the same tick and record.
13. **No mock UI labelled as a working module.** A route appears in navigation only when its backend works.
14. **Integrations**: read the official docs before writing a connector; record links and the date in the connector README. Never invent endpoints. Never scrape or browser-automate against platform terms.
15. **Do not remove approved functionality** without documenting why in ARCHITECTURE_DECISIONS.md and getting approval.

## Stack
Frontend: Next.js (App Router), React, TypeScript strict, Tailwind, `packages/ui` (Radix-based). Backend: Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 + Alembic, PostgreSQL 16 + pgvector, Redis, Temporal (Python SDK), S3-compatible storage. Observability: OpenTelemetry. Package managers: pnpm (JS) and uv (Python).

## Layout
`apps/web`, `apps/api/src/mos/<module>`, agent context reads in `apps/api/src/mos/agent_context` (one layer above the domain modules), Temporal workflows and activities in `apps/api/src/mos/orchestration` (ADR-019; workers run the API image with `python -m mos.cli worker --pool <pool>`), `packages/{ui,api-client,schemas}`, `apps/api/src/mos/connectors/<platform>` (ADR-017), agent definitions in `apps/api/src/mos/agents/definitions/<department>/<id>.v<version>.yaml` (ADR-020), `infra/`, `docs/`, `tests/`. Modules talk through public service interfaces (`mos/<module>/api.py`); import-linter enforces this.

## Design library (owner rule, 2026-12-20)
The app, the landing page and the website draw every style from one CSS library: `packages/ui/src/styles.css` (tokens, glass, buttons, fields, switchers, tiles) and `packages/ui/src/css/*.css`, with the parts in `@mos/ui`. It is shown live at `/css-lib` (marketing.aertrip.com/css-lib). Pages add no CSS of their own: no page-level `.css` files, no `<style>` blocks, no raw colours; inline `style` only for values computed at run time. For anything new, first check the library; if the part is missing, add it to the library (and to `/css-lib`) and then use it. `apps/web/test/css-library.test.ts` enforces this; its list of files not yet moved may only shrink.

## Coding standards
- Python: mypy --strict, ruff, pytest. Domain logic is in services, not routers. No business logic in Temporal workflow code beyond orchestration; IO goes in activities.
- TS: strict, no `any`, eslint, vitest. Use the generated API client only.
- Migrations follow expand/contract, are reversible, and carry no data loss without a two-release window.
- Every write emits an audit event. Every new action type is added to AUTONOMY_POLICY.md and the gateway matrix tests.
- Agent definitions are versioned; prompt or schema changes bump the version and must pass evals: an active version needs a record in `mos/agents/eval_results.json` (`python -m mos.cli agents-eval <agent> --version <n> --org <id> --brand <id> --write`) scoring at least 80% and no lower than the previous version.
- Commits: conventional commits (`feat(measurement): ...`). PRs are small and include tests and doc updates.

## Definition of done
Code, tests (unit, integration, isolation where relevant), docs updated, audit events added, feature flag if user-facing, CI green, PROJECT_STATUS.md updated at each milestone. Never mark simulated, untested or partial work as production-ready.

## Before you finish a session
Update PROJECT_STATUS.md: completed, current, outstanding, blockers, known issues, verification status.
