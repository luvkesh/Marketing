# Product Requirements: AI Marketing & Growth OS

Status: Phase 0 draft v0.1 (2026-12-12). Source: Master PRD v1.0 supplied by Aertrip. This file restates the PRD as numbered, testable requirements, records ambiguities, and links each requirement to the design doc that satisfies it. The PRD itself remains the vision of record; where this file narrows it, the narrowing is listed under "Interpretations".

## 1. Product summary

A multi-tenant SaaS that acts as a full marketing department. Companies manage **objectives, budgets, policies and autonomy**; a hierarchy of AI agents plans, produces, publishes, advertises, measures and optimizes inside deterministic guardrails. Differentiators: verified numeric evidence for every claim, a single knowledge source per company, an integrated workforce, and progressive, revocable autonomy.

## 2. Personas

| Persona | Needs |
|---|---|
| Account Owner | Connect accounts, set budgets, grant/revoke autonomy, emergency pause |
| Marketing Lead | Objectives, strategy review, approvals, reports |
| Brand Manager | Brand profile, claims, QA policy |
| Approver (legal/finance) | Approval queues for claims, spend, sensitive replies |
| Analyst | Metric provenance, attribution, experiments |
| Platform Admin (us) | Tenancy, providers, incidents, cost |
| Agency operator (future) | Many client orgs from one login (see OD-02) |

## 3. Requirement groups

IDs are stable. Priority: M = must for the phase named, S = should. Phase = first phase that delivers it (see DEVELOPMENT_ROADMAP.md).

### 3.1 Tenancy, identity, governance (GOV)
- GOV-01 (M, P1) Every tenant-scoped row carries `organization_id`; Postgres row-level security enforces isolation in addition to application checks.
- GOV-02 (M, P1) RBAC with roles Owner, Admin, Marketer, Approver, Analyst, Viewer; custom roles in P9.
- GOV-03 (M, P2) Every consequential action passes the Action Gateway (policy + budget + autonomy + idempotency) before execution. No agent holds credentials.
- GOV-04 (M, P2) Append-only, hash-chained audit log of every action request, decision, and outcome.
- GOV-05 (M, P2) Pause switches at global, organization, brand, department, channel, campaign scope; effective within 5 s for new actions.
- GOV-06 (M, P2) Autonomy levels 1–5 configurable per (org, department, channel, action type); default Level 1.
- GOV-07 (M, P7) Hard spend limits with atomic reservations; committed / estimated / confirmed spend tracked separately.

### 3.2 Business intelligence (BI)
- BI-01 (M, P1) Company profile, products (price, margin, availability), markets, languages, channels, seasonality, history, budget.
- BI-02 (M, P1) Versioned brand profile (all PRD 3.2 fields), with each field marked `confirmed` or `ai_proposed`.
- BI-03 (M, P3) Brand profile proposal from authorized website/doc ingestion; proposals never auto-confirm.
- BI-04 (M, P1) Audience segments; sensitive attributes blocked by schema (see SECURITY_AND_GOVERNANCE.md §6).
- BI-05 (M, P1) Objectives with priority, KPI, baseline, target, timeframe, constraints, weight.
- BI-06 (M, P1) Knowledge base with documents, chunks, embeddings, and `verified_business_fact` separate from AI observations.

### 3.3 Workforce and orchestration (ORC)
- ORC-01 (M, P2) Agent definitions versioned with all PRD 5.2 fields; I/O validated against JSON Schema.
- ORC-02 (M, P2) Durable workflows (Temporal) resumable after restart; workflow states per PRD 5.3.
- ORC-03 (M, P2) Creator ≠ sole final reviewer enforced by the workflow engine, not by prompt.
- ORC-04 (M, P2) Model gateway: provider abstraction, routing, fallback, quotas, cost ledger, eval sets.
- ORC-05 (M, P2) Loop guards: max depth, max retries, max spend and token budget per workflow.
- ORC-06 (S, P8) Visual workflow builder over the same workflow definitions.

### 3.4 Research and planning (RES / PLN)
- RES-01 (M, P3) Findings carry sources, retrieval timestamp, relevance, evidence grade.
- RES-02 (M, P3) Opportunity scoring with configurable, visible weights; scores labelled "prioritization, not prediction".
- PLN-01 (M, P3) Campaign hierarchy and roadmap → quarter → month → week → day plans.
- PLN-02 (M, P3) Calendar entry fields per PRD §7; every entry links to an objective and KPI.
- PLN-03 (M, P3) AI calendar revisions are proposals or auto-applied per autonomy; all changes versioned.

### 3.5 Creative and assets (CRE)
- CRE-01 (M, P4) Master content object; channel adaptations derived with one of five adaptation modes.
- CRE-02 (M, P4) Asset library with versions, editable sources, licences, generation metadata and cost.
- CRE-03 (M, P4) Multi-stage QA (brief, draft, final, pre-publish); deterministic checks first, AI review second; failures create revision tasks.
- CRE-04 (M, P4) Dedup: perceptual hash + content hash to prevent regeneration.

### 3.6 Publishing and community (PUB / COM)
- PUB-01 (M, P5) Versioned channel capability profiles.
- PUB-02 (M, P5) Publish state is `published` only after platform confirmation or reconciliation; external IDs and URLs stored.
- PUB-03 (M, P5) Idempotency key per (adaptation, channel account, scheduled slot).
- PUB-04 (M, P5) Assisted/export publishing where API automation is not permitted.
- COM-01 (M, P5) Comment/mention ingestion, classification, routine replies within policy, escalation of high-risk items.

### 3.7 Website, SEO, email (WEB)
- WEB-01 (M, P6) CMS connectors (WordPress, Shopify, Webflow) with draft → preview → staging → approve → publish → verify → rollback.
- WEB-02 (M, P6) Protected zones (checkout, legal, account, code) that agents cannot modify.
- WEB-03 (M, P6) Search Console, GA4 and CWV ingestion.
- WEB-04 (M, P6) Consent-based email with suppression list and unsubscribe enforcement.

### 3.8 Paid media (ADS)
- ADS-01 (M, P7) Hero content scoring normalized against channel/format/audience baselines.
- ADS-02 (M, P7) Ad lifecycle per PRD 11.2 with decision records (rationale, data, expected and observed outcome).
- ADS-03 (M, P7) Daily spend reconciliation; discrepancy alerts.
- ADS-04 (M, P8) Optimization blocked when sample size or attribution confidence is below threshold.

### 3.9 Measurement (MEA)
- MEA-01 (M, P2) Versioned KPI registry; formulas executed in code/SQL.
- MEA-02 (M, P2) Every reported number classified (measured, calculated, estimated, forecast, proxy, unavailable) and linked to source records.
- MEA-03 (M, P2) Missing ≠ zero; zero denominators produce `unavailable` with reason.
- MEA-04 (M, P2) Demo data stored with `data_realm = 'demo'` and never mixed into live aggregates.
- MEA-05 (M, P7) Attribution models; attributed vs incremental revenue reported separately; no cross-platform conversion double counting.

### 3.10 Optimization (OPT)
- OPT-01 (M, P8) Experiment records per PRD §16; correlation never labelled causal.
- OPT-02 (M, P8) Multi-objective engine with normalized weights (see §5 below), minimum constraints and hysteresis.
- OPT-03 (M, P8) Learning records promoted to company insights only after evaluation.

### 3.11 Cost (CST)
- CST-01 (M, P2) Every model call, generation, and paid API call costed and attributed to org, department, campaign, workflow.
- CST-02 (S, P4) Value-vs-cost check before expensive generation (video).

## 4. Non-functional requirements
| Area | Target (initial, to validate) |
|---|---|
| Availability | 99.5% app, 99.9% Action Gateway pause path |
| Pause latency | ≤ 5 s to block new external actions |
| API p95 | ≤ 400 ms for reads |
| RPO / RTO | 15 min / 4 h |
| Data residency | Single region at launch; region per tenant in P9 (OD-07) |
| Accessibility | WCAG 2.2 AA |
| Languages | UI English first; content generation multilingual from P4 |

## 5. Objective weighting rule (from the reference mock)

The reference UI shows raw slider values 5 / 5 / 100 / 100 / 70 = **280%**, with a "Normalize to 100%" button. Requirement:
- Sliders store **raw importance** (0–100). Stored weights are always normalized: `w_i = raw_i / Σ raw`. Example → 1.8%, 1.8%, 35.7%, 35.7%, 25.0%.
- The UI shows the normalized split live and never saves a set that does not sum to 100% (± rounding, largest-remainder method for display).
- All-zero raw values are invalid.
- Each objective may also carry a **floor constraint** (e.g. "retention CSAT ≥ 4.2") that weights cannot trade away.
- Weight sets are versioned; decisions record the weight version they used.

## 6. Confirmed context (2026-12-12)
- The product is an independent SaaS. Aertrip is customer #1, with no Aertrip-specific code.
- India is the first market, and the most prominent channels come first.
- AI writes the code and a single founder reviews it.

## 6b. Interpretations made in Phase 0 (review please)
1. "Company" = `organization` (billing + isolation boundary). A company may own several `brands`; knowledge, channels and budgets attach to brand, policies cascade org → brand.
2. Agents are logical roles executed as workflow activities, not long-running processes. The ~70 named agents in the PRD are grouped into 12 departments; many share a runtime template.
3. "Level 5 autonomous strategy" still cannot change governance policies, budgets ceilings, or autonomy levels themselves.
4. Reddit and Snapchat organic are "where permitted"; they start as assisted/export channels until official API access is confirmed.

## 7. Ambiguities and open decisions
See PROJECT_STATUS.md "Open decisions" (OD-01 … OD-14). The most consequential: first tenant (Aertrip itself vs external customers), agency model, launch markets, and which channels are in the first integration wave.

## 8. Traceability
| PRD section | Design doc |
|---|---|
| 2, 20 | SYSTEM_ARCHITECTURE.md, ARCHITECTURE_DECISIONS.md |
| 4, 5 | AGENT_ARCHITECTURE.md, ORCHESTRATION_DESIGN.md |
| 9, 10, 14.3, 20.2 | INTEGRATION_MATRIX.md |
| 12, 13, 14 | KPI_REGISTRY.md |
| 15, 16, 17 | AUTONOMY_POLICY.md, ORCHESTRATION_DESIGN.md §8 |
| 18, 19 | APPLICATION_SITEMAP.md, UI_UX_DESIGN_SYSTEM.md |
| 21 | DATABASE_SCHEMA.md |
| 22 | SECURITY_AND_GOVERNANCE.md |
| 23 | DEVELOPMENT_ROADMAP.md, ENGINEERING_BACKLOG.md |
| 24 | TESTING_STRATEGY.md |
| 25 | COST_MODEL.md |
