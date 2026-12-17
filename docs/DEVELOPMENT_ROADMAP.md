# Development Roadmap

Status: Phase 0 draft v0.1. Phases follow PRD §23. No calendar dates are assigned (PRD instruction); effort is in **engineer-weeks (ew)** ranges, originally sized for ~4 engineers. **Working model (OD-10, decided)**: AI writes the code and one person reviews and merges, so the limits are review bandwidth, external approvals and testing on live accounts, not typing speed. Detailed epics/tasks: ENGINEERING_BACKLOG.md.

The ordering principle from the reference roadmap: **the AI must learn to measure reliably before it is given authority to optimize or spend.** Measurement (P2) precedes all execution phases; spend (P7) precedes autonomy (P8).

## Phase summary
| Phase | Theme | Depends on | Effort (ew) | External lead-time items to start early |
|---|---|---|---|---|
| P0 | Architecture & design | — | 2–3 | Meta/LinkedIn/TikTok/Google developer app registration + business verification |
| P1 | Platform foundation & BI | P0 | 14–20 | IdP choice, cloud account, domain |
| P2 | Orchestration & measurement foundations | P1 | 20–28 | GA4/GSC OAuth consent screen verification; Temporal hosting |
| P3 | Research, strategy, planning | P2 | 12–18 | Search/SEO data provider contracts (OD-04) |
| P4 | Creative production & QA | P2 (P3 for briefs) | 18–26 | Image/video provider contracts, licensing terms |
| P5 | Multichannel organic | P4 | 18–26 | App reviews (Meta, LinkedIn CMA, TikTok audit, YouTube audit) — weeks to months |
| P6 | Website, SEO, owned | P4 (P5 parallel) | 12–18 | ESP choice, sender domains |
| P7 | Paid & commercial | P5, P6 measurement parts | 20–30 | Meta Ads Standard Access, Google Ads developer token standard access |
| P8 | Autonomous optimization | P7 | 16–24 | Enough live data history (≥ 60–90 days) |
| P9 | Enterprise & scale | all | 16–24 | Pen test vendor, SOC 2 auditor (if pursued) |

Total ≈ 150–220 ew of conventional effort. With AI writing code and one reviewer, no reliable conversion to calendar time exists yet. Measure real throughput during P1 and re-estimate before P2.

**Solo-operator adjustments**: prefer managed services (Temporal Cloud, managed Postgres/Redis, hosted IdP); keep PRs small enough to review in under 30 minutes; rely on CI gates (types, tests, isolation suite) as the second reviewer; Aertrip is the first tenant, so validate each phase on Aertrip's real accounts before generalizing.

**Parallelization**: P5 and P6 can run in parallel after P4 core (master content + QA). Integration app reviews should be filed during P1–P2 because approval cycles are the longest external dependency.

## Phase acceptance criteria
Each phase exits only when all criteria pass with automated tests and are recorded in PROJECT_STATUS.md.

### P0
- [x-pending review] All Section 28 docs drafted; diagrams drafted; backlog with dependencies; open decisions listed.
- Exit: Aertrip reviews and resolves blocking open decisions (OD-01, 03, 05, 06, 09, 10).

### P1 — Platform foundation & BI
1. Two orgs onboarded end-to-end via UI; isolation test suite (API + DB + vector + storage) passes with zero cross-tenant reads.
2. RBAC permission matrix tests pass for all six roles.
3. Brand guideline and company profile versioning: create, update, view history, diff, restore.
4. Knowledge upload → chunk → embed → retrieve scoped to brand; `confirmed` vs `ai_proposed` separation visible.
5. Objectives with raw weights normalize correctly (280% example → 1.8/1.8/35.7/35.7/25.0).
6. Audit events recorded for all writes; CI green; deploy to staging via pipeline.

### P2 — Orchestration & measurement
1. Workflow survives worker kill mid-run and resumes without duplicate side effects (chaos test).
2. Agent outputs failing schema are retried then escalated; creator≠reviewer enforced.
3. Action Gateway denies when paused, over budget, or autonomy insufficient (test matrix).
4. GA4 + GSC + Meta insights sync live data; each KPI value traces to raw payload.
5. KPI registry: all v1 formulas unit-tested incl. zero/missing/refund/currency cases.
6. Demo realm data never appears in live aggregates (test).
7. Model gateway fallback when primary provider errors; cost recorded per call.

### P3 — Research & planning
Started 2026-12-14 on demo data, before P2 criterion 4 (live sync) passed, by the owner's decision; tasks in ENGINEERING_BACKLOG.md (Phase 3).
1. Research findings have ≥1 source with retrieval date; unsourced findings rejected.
2. Opportunity scores show breakdown + methodology version.
3. Monthly plan generated for a brand: every calendar entry linked to objective + KPI.
4. Calendar revisions versioned and attributable (human/agent).

### P4 — Creative & QA
Started 2026-12-14 once the P3 backlog was built and its exit criteria passed in tests; tasks in ENGINEERING_BACKLOG.md (Phase 4). The image and video provider is open (OD-16); until it is chosen, assets come from uploads and brand templates.
1. From an approved brief, produce master content + ≥3 channel adaptations with assets.
2. QA failures create revision tasks; 3 failed cycles escalate to human.
3. Asset versions record cost, model, licence, QA history; duplicate generation prevented by hash.

Status 2026-12-14: the P4 backlog is built and the three exit criteria pass in tests (`apps/api/tests/test_p4_exit.py` with scripted agents and the fake image provider, `apps/web/e2e/p4-exit.spec.ts`). Open: the real image and video provider (OD-16; staging and production refuse generation until then) and asynchronous video generation.

### P5 — Organic
Planned 2026-12-14 after the P4 exit criteria passed in tests; tasks in ENGINEERING_BACKLOG.md (Phase 5). Built on simulated connectors first; criterion 1 needs the platform apps the owner registers (Meta, Google, LinkedIn, X) and their reviews.
1. Publish to ≥3 live platforms (subject to approvals) with verified external ids/URLs.
2. Duplicate publish requests (same idempotency key, retries, double clicks) yield one post.
3. Token expiry → account flagged, publications paused, owner notified.
4. Unsupported capability → assisted mode, transparent in UI.
5. Post analytics ingested and shown with provenance.

Status 2026-12-14: the five criteria pass in tests on the simulated platforms (`apps/api/tests/test_p5_exit.py`, through the outbox relay, Temporal and the connector worker; the Studio's scheduling, assisted posting and the home page's notices in `e2e/studio-publishing.spec.ts` and `e2e/integrations.spec.ts`). Criterion 1 on live platforms waits on the platform apps and their reviews (Meta app review, Google verification for `youtube.upload`, LinkedIn Community Management API, an X developer account with credits), then each real connector (5.4.2 to 5.4.6). Since built on the twins: adaptation-mode checks (5.2.1), the community inbox, replies and the community manager agent (5.6), calendar markers and the post-by-hand view (5.4.7), and edit and delete of published posts (5.3.3). Open in the P5 backlog: those real connectors and an email notice.

### P6 — Website/SEO
Planned 2026-12-14; tasks in ENGINEERING_BACKLOG.md (Phase 6), built on simulated CMS, email and WhatsApp twins first. Live criteria need the owner's site access, an email provider with a verified sending domain (OD-12) and a WhatsApp Business Account.
1. WordPress + Shopify change: draft → preview → stage → approve → publish → verify → rollback, all audited.
2. Protected zones cannot be modified (negative tests).
3. SEO metrics from GSC/GA4 only; CWV from CrUX/PSI.
4. Email: unsubscribe honoured within one send cycle; no send to non-consented contacts.

Status 2026-12-15: the four criteria pass in tests on the twins (`apps/api/tests/test_p6_exit.py`, through the outbox relay, Temporal and the connector worker: a WordPress and a Shopify change drafted, previewed, checked, approved by another person, published, verified at the public address and rolled back, every step audited; protected zones refused when drafted, when a zone added later covers an approved or queued change, and by the CMS itself; page numbers only from Search Console and Analytics accounts and Core Web Vitals only from the Chrome UX Report and PageSpeed Insights reader, checked across every registered connector and on the stored observations; email sent only to contacts with consent, and an unsubscribe skipped by the next batch). Browser tests cover the Website, SEO, vitals, page numbers, email, contacts and WhatsApp screens. Criteria on live sites and providers wait for the owner's access: site credentials (WordPress, Shopify), the Search Console and Analytics apps (P2 criterion 4), a product Google API key for CrUX and PageSpeed Insights, an email provider with a verified sending domain (OD-12) and a WhatsApp Business Account. Open in the P6 backlog: those real connectors, WhatsApp broadcasts (6.6.2, they spend: refused until the P7 budget ledger) and the WhatsApp webhook route (6.6.4).

Additions asked by the owner on 2026-12-15 (ENGINEERING_BACKLOG.md, Phase 6 additions): conversations in outside communities (E6.8), trending-topic pages live fast (E6.9) and more organic growth tools (E6.10). Their criteria: no reply where a platform's terms or a community's rules forbid it, at any autonomy level; a trend page is live only once verified and listed in the site's sitemap; no page that repeats one the site has.

### P7 — Paid & commercial
Planned 2026-12-15; tasks in ENGINEERING_BACKLOG.md (Phase 7), built on Meta Ads and Google Ads twins first. Live criteria need the owner's ad accounts, a Meta app with Marketing API access and a Google Ads developer token (OD-17).
1. Concurrent reservations cannot exceed any enclosing budget (property-based + concurrency tests).
2. Daily spend reconciliation with discrepancy alerts.
3. Every ad decision has rationale, data refs, expected outcome; observed outcome back-filled.
4. Attribution views show model and limitations; no cross-platform conversion sums.
5. Emergency pause stops new actions < 5 s and (optionally) pauses platform campaigns.

Status 2026-12-17: the five criteria pass in tests on the Meta Ads and Google Ads twins and first-party orders (`apps/api/tests/test_p7_exit.py`, through the outbox relay, Temporal and the connector worker). Live criteria wait for the owner's ad accounts, the Meta app's review for Marketing API access, a Google Ads developer token, and the live evaluation of the paid media agent.

### P8 — Optimization
1. Optimization refuses action under insufficient data (tests with small samples).
2. Experiments record design, sample size, uncertainty; conclusions reviewed.
3. Autonomous actions stay within delegated boundaries under fuzzed inputs.
4. Decision explanations reproducible from stored data.

Status 2026-12-17: the four criteria pass in tests on demo data and the twins (`apps/api/tests/test_p8_exit.py`, through the real routes and services: a campaign on the Meta Ads twin with fewer impressions and clicks than the organization's thresholds is `insufficient_data` with what it has and needs, proposes nothing and cannot be asked of the gateway, and is scored once ten days are read; an experiment analysis before its planned sample is never a winner; a content experiment on the publishing twins keeps its design, planned sample per arm (from the statistics module), locked design hash, each arm's effect, interval and p-value and the measurement rows used, and its conclusion is accepted only by a reviewer who is not the creator; Hypothesis-fuzzed pauses and budget changes asked by the optimization engine through the real Action Gateway at L4 and L5 run only inside the routine rules at L4 and never past a policy ceiling or the hard budget at L5; each stored optimization decision's observations sum to its stored totals and its stored inputs replay to the same candidates, choice, rationale and expected outcome). Live criteria need 60 to 90 days of the owner's live ad and post data, the live ad accounts (OD-17) and the platforms' app approvals.

### P9 — Enterprise
1. Load test at target scale (OD: e.g. 500 orgs, 50k posts/month, 10M observations/month).
2. Independent tenant-isolation pen test passed.
3. Billing usage reproducible from ledgers.
4. Restore drill meets RPO/RTO.
