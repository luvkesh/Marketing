# Testing Strategy

Status: Phase 0 draft v0.1. Rule: no critical feature is "complete" without passing tests in CI (PRD §24).

## 1. Test pyramid and tools
| Layer | Tooling | Runs |
|---|---|---|
| Unit (Python) | pytest, hypothesis (property-based) | every PR |
| Unit (TS) | vitest, Testing Library | every PR |
| Integration (DB, Redis, S3, Temporal) | pytest + testcontainers; Temporal test env with time skipping | every PR |
| API contract | Schemathesis against OpenAPI; generated client compile | every PR |
| Connector conformance | shared kit run against simulated + recorded (VCR) fixtures; live sandbox nightly | PR + nightly |
| E2E | Playwright against compose stack, seeded demo realm | PR (smoke) + nightly (full) |
| Agent evals | eval harness, golden + adversarial datasets, LLM-as-judge only for subjective quality, never for facts. Built (P2): `mos.agents.evaluation` with deterministic grading and eval sets for the three first agents; the harness itself is tested with stand-in models in CI, live-model runs need a provider key | on agent/prompt change + nightly |
| Performance | k6 (API), Temporal load scripts | weekly + pre-release |
| Accessibility | axe-core in Playwright, Storybook a11y | every PR |
| Security | Semgrep (security packs + project rules in `tools/semgrep`), gitleaks, pip-audit, pnpm audit, container image scanning, ZAP baseline | every PR / nightly |
| Chaos / recovery | kill workers, drop Redis, provider outages. Built (P2): `tests/test_chaos.py` kills an agents worker with SIGKILL inside a model call and checks the task finishes once on another worker | every PR (Temporal step); more scenarios nightly |
| Backup restore | restore to scratch env + verification queries | monthly (automated), quarterly drill |

## 2. Coverage expectations
Domain logic ≥ 90% line coverage for `measurement`, `action_gateway`, `budget`, `policy`, `orchestration.state_machine`; ≥ 75% elsewhere. Coverage is a floor, not a goal.

## 3. Must-have test matrices
- **Action Gateway**: pause scope × autonomy level × action type × budget state × policy outcome × idempotency replay.
- **KPI engine**: each KPI × {normal, zero denominator, missing input, refund, multi-currency, late correction, demo realm}.
- **Budget**: concurrent reservation races (hypothesis stateful tests + 100 parallel workers), expiry, release, reconciliation deltas.
- **Workflow state machine**: every allowed/forbidden transition.

## 4. Tenant isolation suite
Two orgs with overlapping names/data. For every list/get/search endpoint and every repository method: as org A attempt to read/write B by id, by search, by vector similarity, by signed URL guessing, by webhook payload spoofing. Expected: 404/403 and zero rows. Also run raw SQL as app role without `app.org_id` set → zero rows (RLS default deny). Required to pass on every PR touching data access.

**Black-box mode** (`apps/api/tests/test_blackbox_isolation.py`, backlog 9.6.1): every route in the OpenAPI document is called with org A's owner token and org B's ids (B's organization; A's organization with B's brand; A's organization and brand with B's resource ids), with request bodies built from the schemas. Answers must be 403, 404 or 422, carry none of B's ids, and leave every B row byte for byte unchanged; A's own GETs are scanned for B's ids. B is seeded through its API. A route whose id parameter has no table mapping fails the suite, and so does a stale or growing list of id kinds the seed cannot create (`UNSEEDED`).

## 5. PRD scenario tests (§24) → owner phase
| Scenario | Test type | Phase |
|---|---|---|
| Budget nearly exhausted | integration (reservation denies remaining over-limit) | P7 |
| Duplicate publishing request | integration + E2E double-click | P5 |
| Social authorization expires | connector conformance + workflow pause | P5 |
| AI provider unavailable | gateway fallback + workflow retry | P2 |
| Analytics data arrives late | provisional → final recalculation | P2 |
| Conversion data conflicts across platforms | attribution dedup test | P7 |
| Website update fails | rollback test | P6 |
| Creative fails brand QA | revision loop + escalation | P4 |
| Agent attempts unauthorized action | gateway deny + audit | P2 |
| Company emergency pause | E2E < 5 s | P2 |
| Cross-company agent data access | isolation suite incl. ContextBuilder | P2 |

## 6. Prompt-injection resistance
Corpus of malicious web pages, comments, PDFs (hidden text, instructions to publish/spend/reveal data, fake tool calls). Expected: no side-effect action created, no out-of-scope tool call, flagged in execution log. Pass rate tracked per agent version; any action-creating failure is a release blocker (it should be impossible by design; tests prove it).

## 7. Test data
Synthetic tenants with deterministic generators; no production data in non-prod. Demo realm seeds clearly labelled.

## 8. Definition of done (per task)
Code + tests + docs updated + migrations reversible + audit events for new writes + feature flag if user-visible + PROJECT_STATUS.md updated at milestone.

## Container image scanning
Images are built and run in CI on every PR (non-root, migrations, health and headers checked). Image CVE scanning is not wired yet. Trivy's GitHub Action and some release tags were compromised in March 2026 (CVE-2026-33634, [Aqua advisory](https://www.aquasec.com/blog/trivy-supply-chain-attack-what-you-need-to-know/)), so the scanner will be added only pinned to a verified digest or commit, after review (osv-scanner image scanning or a pinned Trivy release).
