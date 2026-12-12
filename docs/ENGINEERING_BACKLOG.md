# Engineering Backlog (dependency-based)

Status: Phase 0 draft v0.1. Granularity: P1 and P2 broken to task level with acceptance criteria (next to build). P3–P9 at epic/feature level with dependencies; they are decomposed to tasks at the start of each phase so they reflect what earlier phases taught us.

Sizes: S ≤ 2 days · M 3–5 days · L 1–2 weeks · XL 2–4 weeks (single engineer). `→` = depends on.

---
## Phase 0 — Architecture (this deliverable)
| ID | Item | Status |
|---|---|---|
| P0-01 | Section 28 documents | Draft done |
| P0-02 | Diagrams | Draft done |
| P0-03 | Backlog | Draft done |
| P0-04 | Resolve open decisions OD-01…OD-14 | Waiting on Aertrip |
| P0-05 | File developer app registrations (Meta, Google, LinkedIn, TikTok, X) | Waiting on Aertrip (needs company accounts) |
| P0-06 | Create repo + commit docs | Waiting on repo decision |

---
## Phase 1 — Platform foundation & business intelligence

### E1.1 Repository & delivery foundation
| ID | Task | Size | → | Acceptance criteria |
|---|---|---|---|---|
| 1.1.1 | Monorepo scaffold (apps/web, apps/api, apps/workers, packages/ui, packages/schemas, connectors, infra) with pnpm + uv | M | P0-06 | `make dev` boots all; lint/typecheck pass |
| 1.1.2 | Docker Compose dev stack: Postgres+pgvector, Redis, MinIO, Temporal dev, Mailpit | S | 1.1.1 | one command up; health checks green |
| 1.1.3 | CI: lint, type (mypy strict, tsc), unit tests, SAST, SCA, secret scan, build images | M | 1.1.1 | PR blocked on failure |
| 1.1.4 | Staging environment IaC (Terraform) + CD | L | 1.1.3, OD-09 | merge to main deploys to staging |
| 1.1.5 | Observability baseline: OTel SDK, structured logs, error tracking | M | 1.1.1 | trace spans API→DB visible |
| 1.1.6 | Module boundary linting (import-linter) | S | 1.1.1 | cross-module private import fails CI |

### E1.2 Identity, tenancy, RBAC
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 1.2.1 | OIDC integration (login, logout, refresh), user provisioning | M | 1.1.1, OD-06 | login via IdP in staging |
| 1.2.2 | Organization, brand, membership models + migrations | M | 1.1.2 | migrations reversible |
| 1.2.3 | RLS policies + `OrgContext` + session `app.org_id` | L | 1.2.2 | isolation tests 1.2.7 pass |
| 1.2.4 | Roles/permission keys + enforcement decorator | M | 1.2.2 | permission matrix tests pass |
| 1.2.5 | Invitations, member management UI | M | 1.2.4, 1.3.1 | invite → accept → role applied |
| 1.2.6 | Audit event service (hash chain) + write interceptor | M | 1.2.2 | every write produces event; chain verify job |
| 1.2.7 | Cross-tenant isolation test suite (API, SQL, storage) | M | 1.2.3 | runs in CI |
| 1.2.8 | MFA enforcement for privileged roles (IdP policy + step-up) | S | 1.2.1 | step-up required on sensitive endpoints |

### E1.3 Application shell & design system
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 1.3.1 | Tokens (light/dark), base components, app shell, sidebar, brand switcher | L | 1.1.1 | Storybook; a11y checks pass |
| 1.3.2 | DataTable, forms, empty/loading/error states | M | 1.3.1 | used by ≥2 pages |
| 1.3.3 | ⌘K command palette + entity search API | M | 1.3.1 | finds products/docs/objectives |
| 1.3.4 | Generated API client from OpenAPI | S | 1.1.1 | CI fails on drift |

### E1.4 Company, brand, products, audiences
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 1.4.1 | Company profile (versioned) API + UI | M | 1.2.3 | history + diff |
| 1.4.2 | Brand guidelines sections (versioned, confirmed/ai_proposed) | L | 1.2.3 | proposal cannot be used as confirmed |
| 1.4.3 | Approved claims with evidence attachments | M | 1.4.2, 1.5.1 | claim requires evidence or explicit "no evidence" flag |
| 1.4.4 | Products (pricing, margin, availability), markets, competitors | M | 1.2.3 | CSV import |
| 1.4.5 | Audience segments with blocked-attribute guard | M | 1.2.3 | special-category attributes rejected |
| 1.4.6 | Onboarding wizard (company → brand → markets → objectives) | L | 1.4.1–1.4.5, 1.6.1 | new org completes onboarding in UI |

### E1.5 Knowledge base
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 1.5.1 | Secure upload (signed URL, type sniff, size, AV scan) | M | 1.1.2 | malicious fixture rejected |
| 1.5.2 | Parse/chunk pipeline (PDF, DOCX, HTML, MD) as worker job | M | 1.5.1 | chunks stored with ordinal |
| 1.5.3 | Embedding via provisional gateway client (full gateway P2) | S | 1.5.2 | embedding model recorded |
| 1.5.4 | Scoped semantic + keyword search | M | 1.5.3, 1.2.3 | cross-tenant query returns 0 |
| 1.5.5 | Verified business facts CRUD (confirm flow) | S | 1.2.3 | confirmer + time stored |

### E1.6 Objectives
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 1.6.1 | Objectives + KPI targets (baseline, target, timeframe, constraints, floor) | M | 1.2.3 | validation of required fields |
| 1.6.2 | Weight normalization service + WeightAllocator UI | M | 1.6.1, 1.3.1 | 280% example normalizes correctly; all-zero rejected; versioned |

### E1.7 Admin
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 1.7.1 | Platform admin minimal (tenants list, suspend) separate audience | M | 1.2.1 | org users cannot reach admin |
| 1.7.2 | Org data export & delete workflows (skeleton) | M | 1.2.6 | export bundle produced |

---
## Phase 2 — Orchestration & measurement foundations

### E2.1 Model gateway
| Task | Size | → | AC |
|---|---|---|---|
| 2.1.1 Provider plugin interface + 2 text providers | L | P1 | fallback on 5xx/timeout tested |
| 2.1.2 Structured output enforcement + repair loop | M | 2.1.1 | invalid JSON never reaches caller |
| 2.1.3 Routing table by task_type/tier, per-org quotas | M | 2.1.1 | quota exceed → typed error |
| 2.1.4 Cost ledger (`model_usage`) + price table versioning | M | 2.1.1 | cost per call stored |
| 2.1.5 Prompt/response logging with redaction | S | 2.1.1 | PII fixtures redacted |
| 2.1.6 Eval harness (offline datasets, CI job) | L | 2.1.2 | regression blocks agent version promotion |

### E2.2 Workflow engine & task model
| Task | Size | → | AC |
|---|---|---|---|
| 2.2.1 Temporal integration, worker pools, namespaces | L | P1 | worker restart resumes |
| 2.2.2 Business state tables + state machine + outbox | L | 2.2.1 | invalid transitions rejected |
| 2.2.3 DAG task scheduler with concurrency limits | L | 2.2.2 | parallel ready tasks run |
| 2.2.4 Approval signals, timers, payload-hash invalidation | M | 2.2.2, 2.4.1 | changed payload voids approval |
| 2.2.5 Loop guards (depth, revisions, spend) | M | 2.2.3 | runaway fixture halts + escalates |
| 2.2.6 Workflow runs UI (list, DAG view, pause/resume) | L | 2.2.3, 1.3.x | live via SSE |

### E2.3 Agent framework
| Task | Size | → | AC |
|---|---|---|---|
| 2.3.1 Agent definition loader + registry (versioned) | M | 2.2.1 | invalid yaml fails CI |
| 2.3.2 ContextBuilder with memory scopes + trust labels | L | 2.3.1, P1 KB | agents receive only declared scopes |
| 2.3.3 Runtime templates (structured, tool_loop, hybrid) | L | 2.3.1, 2.1.2 | tool outside whitelist dropped + logged |
| 2.3.4 Output validation pipeline incl. numeric-claim guard | M | 2.3.3 | uncited numbers flagged |
| 2.3.5 Creator≠reviewer enforcement | S | 2.2.2 | same-agent approval impossible |
| 2.3.6 Workforce UI (hierarchy, agent page, executions, cost) | L | 2.3.1 | |
| 2.3.7 First agents: CMO planner (stub plan), Brand Guardian (QA), Data Analyst (read-only narrative) | L | 2.3.3, E2.6 | end-to-end demo workflow on live data |

### E2.4 Governance core
| Task | Size | → | AC |
|---|---|---|---|
| 2.4.1 Action Gateway (pause, authority, autonomy, policy, idempotency; budget hook stub) | XL | 2.2.2 | decision matrix tests |
| 2.4.2 Pause switches all scopes + UI + break-glass | M | 2.4.1 | < 5 s effect test |
| 2.4.3 Autonomy settings API/UI (default L1) | M | 2.4.1 | resolution rules tested |
| 2.4.4 Policy rules engine v1 (ADR-006) | L | 2.4.1 | versioned rules; dry-run mode |
| 2.4.5 Credential vault integration + execution tokens | M | 2.4.1, OD-09 | agents/worker roles cannot read secrets |
| 2.4.6 Approvals queue UI | M | 2.2.4 | approve/reject with comment |

### E2.5 Connector SDK
| Task | Size | → | AC |
|---|---|---|---|
| 2.5.1 Connector interface, base classes, rate limiter, webhook inbox | L | P1 | conformance test kit |
| 2.5.2 Simulated connectors (demo realm) | M | 2.5.1 | badge shown; realm isolation test |
| 2.5.3 OAuth connect flow UI + token refresh jobs | M | 2.5.1, 2.4.5 | expiry → flagged |

### E2.6 Measurement service
| Task | Size | → | AC |
|---|---|---|---|
| 2.6.1 data_source, sync_run, raw payload storage | M | 2.5.1 | raw immutable |
| 2.6.2 metric_observation (partitioned, append-only, supersedes) | M | 2.6.1 | correction keeps history |
| 2.6.3 KPI registry loader + v1 formulas + rules (ratio of sums, missing≠0, FX, provisional) | L | 2.6.2 | unit tests per KPI incl. edge cases |
| 2.6.4 Calculation engine + provenance API (`explain`) | L | 2.6.3 | value → raw payload traversal |
| 2.6.5 Connectors: GA4, Search Console, Meta insights (read) | XL | 2.5.1, app approvals | live sync in staging |
| 2.6.6 MetricValue component + Inspector drawer + base Analytics page | L | 2.6.4, 1.3.1 | all classifications rendered |
| 2.6.7 Freshness SLAs + stale alerts | S | 2.6.1 | stale badge |

### E2.7 Cost tracking
| 2.7.1 Cost attribution (org/department/workflow/campaign) + dashboard | M | 2.1.4 | totals reconcile with ledger |

---
## Phases 3–9 (epic level)
| Epic | Features | Depends on |
|---|---|---|
| **P3** E3.1 Research agents | market, competitor, trend, keyword, listening agents; source capture + evidence grading | E2.3, E2.1 tool_loop, OD-04 data providers |
| E3.2 Brand profile from website | crawl authorized site → proposals | E3.1, E1.4.2 |
| E3.3 Opportunity engine | scoring model v1, breakdown UI | E3.1, E1.6 |
| E3.4 Strategy & campaigns | strategy versions, campaign hierarchy, CMO planning workflow | E3.3, E2.2 |
| E3.5 Dynamic calendar | month/week/timeline/kanban/list, revisions with history | E3.4 |
| **P4** E4.1 Master content | object model, brief → master workflow | E3.4 |
| E4.2 Copy/image/video generation | gateway media providers, templates, editable sources | E2.1, E4.1 |
| E4.3 Asset library | versions, licences, hashes, dedup, search | E1.5.1 |
| E4.4 QA pipeline | deterministic checks (dims, contrast, char limits, logo detection), AI reviewers, revision loop | E2.3.5, E4.2 |
| E4.5 Creative Studio UI | editor, previews per channel, QA panel | E4.1–E4.4 |
| **P5** E5.1 Capability profiles | versioned profiles per platform | E2.5 |
| E5.2 Channel adaptation | 5 adaptation modes, text-only channels | E4.1, E5.1 |
| E5.3 Publishing engine | schedule, timezone, idempotent publish, verify, reconcile, retry, delete | E2.4.1, E5.1 |
| E5.4 Platform connectors | IG, FB, LinkedIn, YouTube, X; assisted mode others | E5.3, app reviews |
| E5.5 Post analytics | per-post metrics into measurement | E2.6, E5.4 |
| E5.6 Community foundations | inbox ingest, classification, routine reply, escalation | E5.4, E2.4 |
| **P6** E6.1 CMS connectors | WordPress, Shopify, Webflow with staging/rollback | E2.5, E2.4 |
| E6.2 Site audit & SEO | crawl, technical issues, GSC/GA4/CWV | E2.6.5 |
| E6.3 Blog & landing pages | production via E4 pipeline | E4, E6.1 |
| E6.4 Conversion tracking | site events, consent mode | E2.6 |
| E6.5 Email | ESP connector, consent, suppression | E2.4, OD-12 |
| **P7** E7.1 Budget ledger | budgets, atomic reservations, committed/estimated/confirmed | E2.4.1 |
| E7.2 Ads connectors | Meta, Google, LinkedIn, TikTok ads | E2.5, E7.1 |
| E7.3 Hero content | normalized baselines, scoring | E5.5 |
| E7.4 Paid campaign planning & execution | lifecycle, approvals, decision records | E7.1–E7.3 |
| E7.5 Spend reconciliation | daily, discrepancy alerts | E7.2 |
| E7.6 CRM/orders + attribution | first-party conversions, dedup, models | E2.6, E7.2 |
| E7.7 Commercial dashboards | CAC, MER, ROAS (labelled), contribution | E7.6 |
| **P8** E8.1 Experiment engine | design, sample size, analysis, records | E7, E2.6 |
| E8.2 Decision engine | multi-objective, sufficiency gates, hysteresis | E1.6, E2.6, E8.1 |
| E8.3 Anomaly & fatigue detection | statistical detectors | E2.6 |
| E8.4 Autonomous execution | L4/L5 routines, demotion rules | E2.4.3, E8.2 |
| E8.5 Learning records | promotion of validated findings to memory | E8.1 |
| E8.6 Workflow builder | visual editor on workflow definitions | E2.2 |
| **P9** E9.1 Enterprise IAM (SSO/SCIM, custom roles) · E9.2 Billing & usage · E9.3 Report builder · E9.4 Localization · E9.5 Scale & DR · E9.6 Hardening & pen test · E9.7 Integration marketplace SDK | all |

## Critical path
P0 decisions → 1.2.3 RLS → 2.2.2 state machine → 2.4.1 Action Gateway → 2.6.4 provenance → E4.4 QA → E5.3 publishing → E7.1 budget ledger → E8.2 decision engine.
External critical path: platform app reviews (start in P1) → E5.4 / E7.2.
