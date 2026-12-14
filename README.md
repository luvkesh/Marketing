# AI Marketing & Growth OS

Status: Phase 0 (architecture) is complete. Phase 1 (platform foundation) is in progress. See `PROJECT_STATUS.md`.

## Local development
Requires Docker, Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22 with pnpm 10.

```bash
make install          # Python + JS dependencies
make up               # Postgres+pgvector, Redis, MinIO, Temporal dev server, Mailpit
cp .env.example apps/api/.env
make migrate          # schema + local app role (row-level security applies to it)
make api              # http://localhost:8000/healthz and /readyz
make web              # http://localhost:3000
make check            # lint, types, module boundaries, unit tests
make test-integration # needs `make up`
```

## Design documents

Draft v0.1, 2026-12-12. Start with `PROJECT_STATUS.md` (open decisions), then `docs/SYSTEM_ARCHITECTURE.md`.

| Doc | What it covers |
|---|---|
| docs/PRODUCT_REQUIREMENTS.md | Numbered requirements, NFRs, objective-weight rule, interpretations, traceability |
| docs/SYSTEM_ARCHITECTURE.md | Modular monolith, layers→modules, runtime, isolation, repo structure, dependencies |
| docs/AGENT_ARCHITECTURE.md | Agent definition schema, departments, memory scopes, validation, evals |
| docs/ORCHESTRATION_DESIGN.md | Temporal, state machine, DAG planning, reliability, approvals, decision engine |
| docs/DATABASE_SCHEMA.md | Logical model of every PRD entity, indexing, retention, backups |
| docs/API_SPECIFICATION.md | Conventions, MetricValue envelope, resource surface, internal contracts |
| docs/KPI_REGISTRY.md | Registry format, formulas, calculation rules, classification, attribution |
| docs/INTEGRATION_MATRIX.md | Connector interface, platform matrix and constraints, assisted mode, waves |
| docs/SECURITY_AND_GOVERNANCE.md | Threat model, Action Gateway, emergency controls, data protection |
| docs/AUTONOMY_POLICY.md | Levels, action catalogue, routine definitions, always-human list, thresholds |
| docs/UI_UX_DESIGN_SYSTEM.md | Tokens, components, MetricValue rendering, WeightAllocator |
| docs/APPLICATION_SITEMAP.md | Routes per module and the phase in which each becomes functional |
| docs/DEVELOPMENT_ROADMAP.md | Phase dependencies, effort ranges, acceptance criteria |
| docs/ENGINEERING_BACKLOG.md | P1–P2 tasks with AC, P3–P9 epics, critical path |
| docs/TESTING_STRATEGY.md | Pyramid, matrices, isolation suite, PRD scenarios, injection tests |
| docs/DEPLOYMENT_ARCHITECTURE.md | Environments, topology, CI/CD, DR |
| docs/COST_MODEL.md | Cost capture, value check, controls, assumptions |
| docs/RISK_REGISTER.md | 19 risks with mitigations |
| docs/ARCHITECTURE_DECISIONS.md | ADR-001 … ADR-014 (all Proposed) |
| PROJECT_STATUS.md | Status, blockers, 14 open decisions |
| CLAUDE.md | Persistent engineering instructions for development sessions |
| docs/diagrams/ | 8 Mermaid sources + rendered SVGs |
