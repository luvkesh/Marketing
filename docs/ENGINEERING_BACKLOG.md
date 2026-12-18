# Engineering Backlog (dependency-based)

Status: Phase 0 draft v0.1, P3 decomposed 2026-12-14. Granularity: P1, P2 and P3 broken to task level with acceptance criteria. P4–P9 at epic/feature level with dependencies; they are decomposed to tasks at the start of each phase so they reflect what earlier phases taught us.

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
| 1.4.6 | Onboarding wizard (company → brand → markets → objectives) | L | 1.4.1–1.4.5, 1.6.1 | new org completes onboarding in UI. **Built 2026-12-17**: guided setup at `setup` (business and markets, goals, competitors, connect accounts), e2e `setup-wizard.spec.ts` |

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
## Phase 3 — Research, strategy, planning (task level, 2026-12-14)
Started on demo data before P2 exit criterion 4 (live GA4/GSC/Meta sync), by the owner's decision of 2026-12-14; criterion 4 stays open and is closed when the OAuth apps exist. P3 exit criteria are in DEVELOPMENT_ROADMAP.md.

**Ground rules for P3.**
- **Sources without a data provider.** OD-04 (paid research/SEO/listening data) is open, so research uses only: the brand's knowledge base, its own measurement data (demo or live), Search Console queries, and public web pages a person adds by URL. Those pages are fetched once by the worker, honouring robots.txt, with an SSRF guard and a size cap, and kept as a snapshot with a content hash. Nothing is crawled at scale. Competitor research reads only pages a person added. Keyword volumes, trends and social listening wait for OD-04.
- **Demo stays demo.** Every P3 record (finding, opportunity, strategy, campaign, calendar entry) carries `data_realm`. It is `demo` when any input is demo, is badged in the UI, and live views exclude it by default.
- **Agents are drafts until evaluated.** New agent definitions ship as `draft`. Activating one needs a recorded eval of at least 80% (CLAUDE.md), which needs a Claude API key for a live run. Until then they run in tests and evals only, and the workflows that use them are built and tested on the fake provider.
- **Deterministic where it decides.** Opportunity scores, plan validation (every entry links to an objective and a KPI) and revision rules are code, not model output. Models propose; code checks.

### E3.1 Research store and agents
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 3.1.1 | `research_source` (kind: knowledge_document, web_page, metric, search_console_query; retrieved_at, content_hash, storage_key, publisher, url) and `research_finding` (topic, summary, relevance 0–1, evidence_grade A–D, realm, created_by user or agent execution) with a source join; API list/create/read/archive; RLS and isolation tests | M | 2.6.1, 1.5.1 | a finding without a source, or with a source lacking `retrieved_at`, is refused (P3 exit 1); grade capped by its best source (a page alone cannot be A) |
| 3.1.2 | Capture internal sources: cite a stored KPI calculation (its value, period, inputs and a hash; built 2026-12-14). Search Console query rows moved to 3.1.6, since the Search Console sync stores daily totals only | S | 3.1.1 | citing a demo metric makes the finding demo; an unavailable value cannot be cited |
| 3.1.3 | Capture a public web page by URL: worker fetch with robots.txt, SSRF guard (no private ranges, no redirects to them), 2 MB cap, HTML-to-text, snapshot in S3, audit | M | 3.1.1, 2.2.1 | blocked by robots.txt → `refused` with the reason; never fetched twice for the same finding |
| 3.1.4 | Research page: findings by topic with grade, sources and retrieval dates, demo badge, add a source, archive | M | 3.1.1, 1.3.1 | every finding shows its sources; unsourced cannot be saved |
| 3.1.5 | Research agent v1 (D2 Market & Competitor, `llm_tool_loop`, read tools: knowledge search, source read, metrics, findings) emitting `research.findings@1`; eval set (golden, edge, adversarial) | L | 3.1.2, 2.3.3 | output findings cite only sources it read; uncited claims rejected by validation |
| 3.1.6 | Search Console queries: sync per-query rows (a new connector resource; part 1 built 2026-12-14: `search_queries`, KPIs `search_query_*`) and cite them as sources (part 2 built 2026-12-14: brand search terms, query reports cited as `search_query_report` sources); keyword agent v1 (part 3 built 2026-12-14: `d2.keyword_analyst`, a draft until evaluated); the page (part 4 built 2026-12-14: `/research/search-queries`; 3.1.6 complete); keyword agent v1 on them (clusters, branded/non-branded by brand-term rules, opportunities as findings) | M | 3.1.5, 2.6.5 GSC | numbers come from measurement, never from the model |

### E3.2 Brand profile from website
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 3.2.1 | Read the brand's own site (owner confirms the domain; sitemap or up to 50 pages; robots.txt) into knowledge sources (part 1 built 2026-12-14: site reads into research web page sources; part 2 built 2026-12-14: the draft `d2.brand_profiler`; part 3 built 2026-12-14: the `ProfileDraft` workflow and API filing its proposals as AI-proposed guideline sections; part 4 built 2026-12-14: the "Our website" page; 3.2.1 complete), then a draft agent proposes brand profile changes (voice, products, audiences) as reviewable proposals | L | 3.1.3, 1.4.2 | nothing in the profile changes without a person accepting each proposal |

### E3.3 Opportunity engine
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 3.3.1 | `content_opportunity` + scoring model `opportunity-score@1` in code: factors objective alignment, audience fit, evidence strength (from finding grades), demand signal (Search Console; unavailable if none), effort, risk; brand-level weights (normalized like objective weights, versioned) | M | 3.1.1, 1.6.2 | score breakdown and methodology version stored and returned (P3 exit 2); a missing factor is `unavailable`, never 0, and the coverage is shown; labelled "prioritization, not prediction" |
| 3.3.2 | Opportunities page: ranked list, breakdown per factor, weights editor (with preview), status (new, accepted, rejected, planned) | M | 3.3.1 | changing weights rescores and records the version |
| 3.3.3 | Opportunity analyst agent (D3) turns findings into candidate opportunities (topic, description, risks, linked findings); scoring stays in code | M | 3.3.1, 3.1.5 | an opportunity without a linked finding is refused |

### E3.4 Strategy and campaigns
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 3.4.1 | `marketing_strategy` versions per brand and period (summary, pillars, linked objectives; draft → in review → approved, creator ≠ approver) and `campaign` hierarchy (parent, type, objectives, KPIs, start/end, status); API, audit, isolation | M | 1.6.1, 2.4.4 | approving needs `strategy.approve`; an approved version is immutable; a new version supersedes |
| 3.4.2 | Strategy and campaigns pages (version history and diff, campaign tree) | M | 3.4.1 | |
| 3.4.3 | Monthly planning workflow (Temporal): context (objectives, KPI targets, accepted opportunities, findings) → CMO planner draft (`cmo.monthly_plan@1`) → deterministic validation → Brand Guardian review → proposal for approval at the brand's autonomy | L | 3.4.1, 3.5.1, 2.2.6 | every calendar entry links to an existing objective and a KPI in the registry (P3 exit 3); invalid entries are returned to the planner once, then escalated |

### E3.5 Dynamic calendar
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 3.5.1 | `calendar_entry` (campaign, pillar, objective, KPI, topic, audience, channel, format, planned_at in brand time zone, status) and `calendar_entry_revision` (every change with actor type and id, reason, before/after); API | M | 3.4.1 | revisions are append-only and name a person or an agent execution (P3 exit 4) |
| 3.5.2 | Calendar views: month, week, list, kanban (status), timeline (campaigns) | L | 3.5.1, 1.3.1 | keyboard accessible; demo entries badged |
| 3.5.3 | AI revisions: an agent's change to an entry is a proposal, or applied directly when autonomy allows `calendar.revise_future` (entries more than 48 h ahead); people accept or reject proposals | M | 3.5.1, 2.4.3 | the gateway matrix covers `calendar.revise_future`; nothing within 48 h changes without a person |

### E3.6 Exit
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 3.6.1 | P3 exit demo: on a demo brand, research → opportunities → approved strategy → monthly plan → calendar with a revision, end to end (API test + e2e) | M | all above | the four P3 exit criteria are each shown by a test |

## Phase 4 — Creative production & QA (task level, 2026-12-14)
Started 2026-12-14, after the P3 exit criteria passed in tests (3.6.1) and the P3 backlog was built, by the owner's standing instruction to continue straight into later phases. P4 exit criteria are in DEVELOPMENT_ROADMAP.md.

**Ground rules for P4.**
- **Text from Claude, media behind an interface.** Copy is written by agents on the model gateway (OD-08: Claude API, Bedrock as backup). Images and video come from a `MediaProvider` interface in `mos.model_gateway` with a fake provider in tests; the real provider waits for OD-16. Until then assets come from uploads and from brand templates rendered in code.
- **Agents are drafts until evaluated**, as in P3: new creative and QA agents ship as `draft` and run in tests and evals only until a live eval scores at least 80%.
- **Every asset version is accountable**: storage key, MIME type, size, dimensions or duration, SHA-256, a perceptual hash for images, origin (uploaded, generated, rendered), licence, generation metadata (provider, model, inputs hash) and cost in integer USD nanos, like agent runs. The same bytes are never stored twice for a brand, and the same generation request is never paid for twice.
- **Deterministic checks first, AI review second.** Character limits, prohibited terms, unapproved claims, formats, dimensions, contrast and licences are checked in code; the Brand Guardian reviews only what passes them. A failure creates a revision task; the third failed cycle escalates to a person (ORCHESTRATION_DESIGN.md §6).
- **Creator ≠ final reviewer** for briefs and master content, enforced by the workflow engine.
- **Nothing is published in P4.** Publishing, capability profiles per platform and the five adaptation modes in full arrive in P5 (E5.1–E5.3); P4 adapts master content to at least three channel formats with assets, ready for P5.
- **Platform limits come from official docs**, with links and dates recorded next to them (CLAUDE.md constraint 14).

### E4.1 Briefs and master content
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 4.1.1 | (built 2026-12-14; permission `content.approve` for owners, admins and approvers) `content_brief` versions from a calendar entry (objective, KPI, audience, channel and format, topic, key messages, approved claims to use, CTA, due date); draft → in review → approved or rejected, creator ≠ approver; API, audit, isolation | M | 3.5.1, 1.4.3 | a brief can name only approved, unexpired claims of its brand; an approved brief is read-only |
| 4.1.2 | (built 2026-12-14) `master_content` versions for an approved brief (concept, headline, core message, body, claims, CTA, audience); immutable versions, status draft → in QA → approved or rejected; API, audit, isolation | M | 4.1.1 | every version names its author (person or agent run); approving needs a QA pass on that version |
| 4.1.3 | (built 2026-12-14; draft until a live evaluation passes) Copywriter agent `d4.copywriter@1` (draft, `llm_tool_loop` with guideline, claim and knowledge read tools) emitting `creative.master_copy@1`; guards: claims only from the brief, no figures absent from facts or claims, length limits; eval set with an adversarial case | M | 4.1.2, 2.3.3 | an invented claim or figure blocks the output |
| 4.1.4 | (part 1 built 2026-12-14: `content_production` records, cycles kept from the agents' stored runs, a failed cycle returns the version to its writer with the problems, the third escalates, API; part 2 the `ContentProduction` Temporal workflow and relay route; adaptations by the social writer follow) `ContentProduction` workflow: approved brief → copywriter → deterministic checks → Brand Guardian review → people approve the master; revision loop, the third failed cycle escalates to a person | L | 4.1.3, 4.4.2 | a QA failure creates a revision task with the failed checks |

### E4.2 Adaptations, templates and media
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 4.2.1 | (built 2026-12-14; `mos.creative.formats`, sources in INTEGRATION_MATRIX §8) Format limits in code for each calendar channel format (text length, hashtags, image sizes and aspect ratios, video length, file size), from official platform docs with links and dates | S | 3.5.1 | every format used by the calendar has limits or says why it has none |
| 4.2.2 | (built 2026-12-14: part 1 `channel_adaptation` versions, format-limit refusal, QA checks `format_limits@1` and `assets_usable@1`, API; part 2 draft agent `d4.social_writer@1` with its guard per format limits; part 3 `adaptation_production` records: a person picks the formats and assets, cycles kept from the agents' stored runs, refused or failing formats go back to the writer with the problems, the third cycle escalates, API; part 4 the `AdaptationProduction` Temporal workflow and relay route) `channel_adaptation` versions (master version, channel, format, mode reuse/minor/convert/redevelop/original, copy, asset versions); adapter agent `d4.social_writer@1` (draft) emitting `creative.adaptations@1` for the brief's channels; guards per format limits | M | 4.1.2, 4.2.1 | an adaptation over a format's limit is blocked, never cut silently |
| 4.2.3 | (part 1 built 2026-12-14: `mos.creative.templates` layouts as JSON instead of SVG (canvas, text, image, logo and colour slots), rendered in a sandboxed child; text wraps by words and refuses instead of cutting; text contrast measured on the pixels behind each text box; part 2 built 2026-12-14: layouts kept as `template` asset versions, `POST /assets/renders` draws a template version with the brand's texts, images and logo as a new `rendered` image asset, deduplicated by template, text and image bytes, with its editable source and an owned licence from its inputs' dates; part 3 built 2026-12-14: QA checks `text_contrast@1` and `logo_present@1` on adaptations showing renders, and the text drawn on renders checked with the copy) Brand templates: SVG layouts with text, logo and image slots in brand colours, rendered to PNG in a worker; the template and its inputs are the editable source; text contrast checked in code | M | 4.3.1 | the same template and inputs render the same bytes (one asset version) |
| 4.2.4 | (part 2 built 2026-12-14: `POST /assets/generations` makes an image as an asset version that goes through the upload checks, with its generation record, cost and a generated licence; part 1 built 2026-12-14: `MediaGateway` with the `MediaProvider` interface, prices per image, fallback, quotas and spend limits in the `model_usage` ledger, the deterministic fake; staging and production have no provider until OD-16) `MediaProvider` interface (image and asynchronous video generation) in the model gateway with cost and limits per request, a fake provider for tests, and the real provider chosen in OD-16 | M | 2.1.1, 2.1.4, OD-16 | a generation records provider, model, inputs hash and cost; a provider error fails the task with the reason |

### E4.3 Asset library
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 4.3.1 | `creative_asset`, `asset_version`, `asset_license` (built 2026-12-14: part 1 assets and versions, image upload with type, malware, size, hash and perceptual-hash checks, dedup per brand, search and archive; part 2 append-only licences with basis, terms, scope and dates, licence state in the brand's time zone, library filter by licence state): upload through a presigned S3 URL and the malware scan (as knowledge documents, 1.5.1), SHA-256 unique per brand, perceptual hash for images, licence with scope and expiry, origin and generation metadata; API, audit, isolation, export and purge | L | 1.5.1 | uploading the same bytes again returns the existing version; a near-duplicate image is flagged |
| 4.3.2 | (built 2026-12-14 for images: the key is `inputs_hash` of provider, model, prompts, ratio, seed and format; a match among the brand's stored or verifying generated versions is returned with `reused` and cost 0; renders built with templates part 2: keyed by template, text and image bytes) Generation dedup: a generation or render request keyed by a hash of provider, model, prompt and inputs returns the existing version instead of generating again | S | 4.3.1, 4.2.4 | a repeated request costs nothing and says it reused a version |
| 4.3.3 | (built 2026-12-14: `/assets` grid with filters, upload, generation and licence badges; `/assets/:id` versions, licences, new version, archive; the expired licence blocks use through QA `licences_valid@1`) Asset library page: grid and list, search by title, tag, kind and licence, versions with their metadata, licence and expiry badges, upload | M | 4.3.1 | an expired licence is shown and blocks use in new adaptations |

### E4.4 QA pipeline
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 4.4.1 | (built 2026-12-14: part 1 `qa_review`, registry with `prohibited_terms@1`, `claims_usable@1`, `figures_from_claims@1`; format, image and file checks are `format_limits@1` with adaptations (4.2.2); part 2 `disclosures_present@1` from `approved_claim.disclosure` and `licences_valid@1`; text contrast and logo slot are measured on templates: `text_contrast@1` and `logo_present@1` built with 4.2.3 part 3) `qa_review` per subject version and stage (brief, draft, final, pre-publish) with check results; deterministic check registry (format limits, prohibited terms, unapproved or expired claims, required disclosure, image size and aspect ratio, file size, text contrast, logo slot used, licence valid) | M | 4.1.2, 4.2.1, 4.3.1 | a failing check names the field and the rule; checks are code, versioned |
| 4.4.2 | (part 1 built 2026-12-14: `qa.ai_request` refuses until the checks passed, `qa.record_ai` keeps the Brand Guardian's verdict from its run as a `final` review, approval needs it passed; revision tasks and the three-cycle escalation are the content production workflow's, 4.1.4) AI review after a deterministic pass (`brand_guardian.review@1`); failures create revision tasks; three failed cycles escalate to a person | M | 4.4.1, 2.3.5 | the AI reviewer never runs on a subject that failed a deterministic check |

### E4.5 Creative Studio
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 4.5.1 | (built 2026-12-14: `/studio` brief list and start from a calendar entry; `/studio/briefs/:id` edit, send for review, approve, reject, back to draft, new version) Briefs pages: start a brief from a calendar entry, review and approve | M | 4.1.1 | the creator cannot approve their own brief |
| 4.5.2 | (built 2026-12-14: master content write/revise, Send to QA, approve, reject, back to draft; QA panel with each check's findings; adaptation editor with live limit counters mirroring `mos.core.text_length` and an ordered image picker with licence state; adaptation pages with media in order. Platform-styled previews not built: copy and media are shown as saved) Studio: master content editor with versions, adaptations per channel with previews and limit counters, QA panel with each check, asset picker | L | 4.1.4, 4.2.2, 4.3.3, 4.4.2 | keyboard accessible; demo content badged |

### E4.6 Exit
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 4.6.1 | (built 2026-12-14: part 1 `GET /asset-versions/{id}/qa-history` and the asset page's QA history; part 2 `tests/test_p4_exit.py` and `e2e/p4-exit.spec.ts` show the three exit criteria) P4 exit demo: an approved brief → master content → three channel adaptations with assets → QA with one failed cycle and its revision; asset versions show cost, model, licence and QA history; a repeated generation is refused as a duplicate (API test + e2e) | M | all above | the three P4 exit criteria are each shown by a test |

## Phase 5 — Multichannel organic (task level, 2026-12-14)
Planned 2026-12-14, once the P4 backlog was built and its three exit criteria passed in tests (4.6.1), by the owner's standing instruction to continue straight into later phases. P5 exit criteria are in DEVELOPMENT_ROADMAP.md. Platform order follows OD-05 (India first): Instagram, YouTube, Facebook Pages, LinkedIn Pages, X; WhatsApp Business (OD-15) sends templates to opted-in contacts, which is messaging rather than posting, so it follows in P6 with email consent (E6.5).

**Ground rules for P5.**
- **Every publish is an `ActionRequest`** (`content.publish`, `content.edit_published`, `content.delete`) evaluated by the Action Gateway with the brand's autonomy, policies and pause switches; connectors run only with an execution token the gateway issued (CLAUDE.md constraint 2). The first publish on a new channel account always needs a person (AUTONOMY_POLICY.md).
- **Published means verified**: a post is `published` only once the platform's own read returns it (id and permalink); a send that timed out is `unknown` and is reconciled by reading before any retry (constraint 9).
- **One post per publication**: the idempotency key is the publication's id, unique in the database; retries, double clicks and replays read before they write.
- **Approved and checked on the day**: only an approved adaptation whose newest QA passed can be scheduled, and a `pre_publish` QA review runs again at the due time (claims and licences valid that day, prohibited terms as they are then); a failure holds the publication for a person.
- **Simulated first, live when credentials exist**: every connector has a simulated twin (`data_realm='demo'`, badged) with injectable failures; live calls need the platform apps the owner registers (Meta, Google, LinkedIn, X) and their reviews. Nothing scrapes or automates a browser against platform terms; without API access the publication goes to assisted mode.
- **Docs before code**: each connector's README lists the official pages read and the date (constraint 14); platform costs (X charges per post) go to COST_MODEL.md and the usage ledger.

**Read 2026-12-14 (official docs).** Instagram: container → `media_publish`, JPEG only at a public URL, containers expire after 24 hours, 100 API-published posts per account per moving 24 hours (`content_publishing_limit`), carousels up to 10, no native scheduling ([content publishing](https://developers.facebook.com/docs/instagram-platform/content-publishing/)). Facebook Pages: `/{page}/feed` and `/{page}/photos` with a Page token and `pages_manage_posts`; native scheduling 10 minutes to 30 days ahead; delete by post id ([posts](https://developers.facebook.com/docs/pages-api/posts)). LinkedIn: `POST /rest/posts` with `Linkedin-Version` (202611) and `w_organization_social`, images through `/rest/images?action=initializeUpload`, the post URN in `x-restli-id`, idempotent deletes ([Posts API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api), [Images API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/images-api)). YouTube: `videos.insert` costs 1 unit of a separate 100-uploads-a-day bucket per project; uploads from unverified projects are no longer locked private ([videos.insert](https://developers.google.com/youtube/v3/docs/videos/insert), [quota and audits](https://developers.google.com/youtube/data/guides/quota_and_compliance_audits)). X: `POST /2/tweets` (OAuth 2.0 user context, `tweet.write`), images through `POST /2/media/upload` (JPG, PNG, GIF or WEBP up to 5 MB), pay-per-use at USD 0.015 a post and USD 0.20 for a post with a URL ([create post](https://docs.x.com/x-api/posts/create-post), [media upload](https://docs.x.com/x-api/media/upload-media), [pricing](https://docs.x.com/x-api/getting-started/pricing)).

### E5.1 Capability profiles
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 5.1.1 | **Built (simulated platforms).** Publishing capabilities in each platform's versioned `CapabilityProfile`: the channel formats it publishes, media it accepts, native scheduling or ours, edit and delete support, how a post is verified, documented caps (Instagram 100 a day, YouTube 100 uploads a day per project), per-post cost, unavailable markets, docs and date; `GET /capabilities` | M | 4.2.1, 2.5.1 | every calendar placement maps to a profile that publishes it by API, by assisted mode, or not at all, with the reason |
| 5.1.2 | **Built.** Publish mode per connected account: `api` when the account's sign-in granted the publishing scopes and the profile publishes the format, else `assisted`; shown wherever an account is chosen | S | 5.1.1, 2.5.3 | a missing scope or format shows assisted mode with the reason, never a failing publish |

### E5.2 Channel adaptation
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 5.2.1 | **Built (QA check `adaptation_mode@1` in `mos.creative.checks`; text-only X, LinkedIn and Facebook posts already need no media, now tested; the Studio's editor defaults to convert and explains the check).** Adaptation modes checked: `reuse` must equal the master's text, `minor` stays within a small edit distance of it, the others are free; QA check `adaptation_mode@1`; text-only formats (X, LinkedIn, Facebook text posts) need no media | S | 4.2.2, 4.4.1 | a "reuse" that changed the text fails QA naming the field |

### E5.3 Publishing engine
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 5.3.1 | **Built.** `publication`: one approved adaptation to one connected account at a time in the brand's time zone (stored UTC); states planned → scheduled → publishing → published / failed / unknown / held / cancelled / deleted, assisted_pending; unique idempotency key; external id, permalink, verified_at, attempts; API to schedule, reschedule, cancel; audit | M | 4.2.2, 2.4.1 | only an approved adaptation whose newest QA passed can be scheduled; one open publication per adaptation and account |
| 5.3.2 | **Built.** `PublishWorkflow` (Temporal): at the due time a `pre_publish` QA review, then an `ActionRequest` `content.publish`; on allow, the connector runs with the execution token and the publication's idempotency key; `unknown` reconciles by reading before any retry; `published` only after the platform's read verifies it | L | 5.3.1, 2.4.1, 2.2.3 | a timeout after send never posts twice; a QA or policy refusal holds the publication with the reason |
| 5.3.3 | **Built, except an email notice: the brand's home lists held, failed and unknown publications and expired accounts with the reason (in-app notice), and the hold is an event on the brand's stream; edit and delete of published posts: `publication_change` (migration 0067), `mos.publishing.changes`, the `PublicationChange` workflow, `POST/GET publications/{id}/changes`, `GET …/changeable`, the Studio's Update and Delete buttons (an edit sends a newer approved version's text, same media).** Failures: transient errors retry with backoff inside the slot; an expired or revoked sign-in flags the account `reauth_required`, holds its open publications and notifies the owner; a permanent error fails with the platform's reason; delete and edit of published posts through the gateway | M | 5.3.2, 2.5.3 | P5 exit 3 shown by a test with the simulated connector |
| 5.3.4 | **Built.** Duplicate protection: the same publication submitted twice, retried after a crash, replayed by Temporal or clicked twice yields one post (the simulated connector counts sends) | S | 5.3.2 | P5 exit 2 shown by a test |
| 5.3.5 | **Built (API; the Studio task view comes with 5.4.7).** Assisted mode: when the account or format cannot publish by API, a task for a person with the final copy, downloads and the time; the person pastes the post's URL, which must match the platform's URL pattern; marked "assisted, unverified" until a connected read finds it | M | 5.3.1, 5.1.2 | P5 exit 4: the UI says why it is assisted |

### E5.4 Platform connectors
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 5.4.1 | **Built (connectors; the engine uses them from 5.3.2).** Simulated publishing for Instagram, Facebook, LinkedIn, YouTube and X: deterministic ids and permalinks, reads that verify, injectable transient, auth-expired, rate-limited and unknown-after-send failures | M | 5.3.2 | the engine's tests run on it; its posts are demo and badged |
| 5.4.2 | Instagram publishing (Facebook Login path): image and carousel containers from short-lived presigned JPEG URLs, container status polling, `media_publish`, the publishing limit read first, verify by reading the media's permalink; reels once video assets exist | L | 5.4.1, 2.6.5, app review | a container that errors or expires fails with Meta's reason |
| 5.4.3 | Facebook Page publishing: text and photo posts with the Page token, Meta's scheduling not used (ours is), verify by reading the post, delete | M | 5.4.1, 2.6.5, app review | a post is verified with its permalink |
| 5.4.4 | LinkedIn organization posts: LinkedIn sign-in provider (`w_organization_social`, `r_organization_social`), Images API upload, Posts API with the pinned `Linkedin-Version`, verify by reading the post URN, delete | L | 5.4.1, 2.5.3, Community Management API access | the version header is pinned and checked against LinkedIn's sunset dates |
| 5.4.5 | X posts: OAuth 2.0 with PKCE (`tweet.read`, `tweet.write`, `users.read`, `media.write`, `offline.access`), media upload, create post, verify by reading it, delete; the per-post charge recorded in the usage ledger before the send and reconciled after | M | 5.4.1, 2.5.3, X developer account | a post with a URL is priced at the URL rate |
| 5.4.6 | YouTube uploads: video assets (MP4 inspected for duration, size and frame rate) in the asset library, resumable `videos.insert` with privacy and our scheduling, verify by `videos.list`; quota per project tracked | L | 5.4.1, 4.3.1, Google verification of `youtube.upload` | an upload over the day's quota waits for the next day instead of failing |
| 5.4.7 | **Built (part 1: the Studio's Publishing card and `/studio/publishing`; part 2: calendar markers from `publication.calendar_entry_id` (migration 0066) and `GET publications?calendar_from=&calendar_to=`, tries shown, and the post-by-hand view with copy to paste and media to download; e2e `studio-publishing.spec.ts`).** Publishing in the Studio and calendar: schedule an approved adaptation to a connected account, see its state, verified link, attempts and reason, cancel or reschedule; calendar entries show scheduled and published posts; assisted tasks with copy and downloads | L | 5.3.x, 4.5.2 | simulated accounts and posts are badged |

### E5.5 Post analytics
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 5.5.1 | **Built for the simulated platforms (`post_metrics` sync, `mos.measurement.posts`, `GET …/publications/{id}/metrics`, numbers on the adaptation's Publishing card); each real connector adds its own read.** Per-post metrics (Instagram media insights, Facebook post insights, LinkedIn share statistics, X public metrics, YouTube Analytics) synced into measurement for each verified post, by post entity, with the raw response kept; shown on the publication with provenance and freshness | L | 5.4.x, 2.6.5 | P5 exit 5: a post's numbers trace to the stored response; missing is not zero |

### E5.6 Community foundations
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 5.6.1 | Comments on the brand's verified posts read into an inbox (read-only sync), classified by a draft agent (question, praise, complaint, spam, escalate). Built in part (part 1): `mos.community` (`community_comment`, migration 0063), the twins' `post_comments` resource, ingest from the account's sync (API route and the scheduled `integration_sync` activity), the deterministic `escalation_terms@1` rule (the always-human topics of AUTONOMY_POLICY.md section 4, English and Hindi words) escalating as comments arrive, people's decisions, the `/community` inbox and Home's attention item. Part 2 built: the draft agent `d9.community_manager@1` (eval set, guard), `community_triage` (migration 0065), the `CommunityTriage` workflow, suggestions applied only to comments nobody sorted, its escalations sent to a person, and the inbox's request card; it passed its live evaluation (7/7) and is active (PR #179) | M | 5.4.x | nothing is replied to automatically |
| 5.6.2 | Routine replies drafted by an agent, sent only as `community.reply` through the gateway after approval; escalation topics (AUTONOMY_POLICY.md) always go to a person. Built in part (part 1): people write replies in the inbox; `community_reply` (migration 0064), `mos.community.replies` (request, and one attempt per gateway request as the person who wrote it, verified by the platform's read, an unknown outcome read before any retry), the `Reply` workflow (relay starts it on `community.reply.requested`; attempts on the connectors pool), the twins' `community.reply`, the inbox's Reply form and reply states. Part 2 built: the community manager's suggested replies fill the inbox's Reply box for a person to edit and send (dropped when they name an always-human topic or are too long for the platform); a reply longer than the platform takes is refused (`reply_too_long`) | M | 5.6.1, 2.4.1 | a reply on an escalation topic is never sent without a person |

### E5.7 Exit
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 5.7.1 | **Built on the simulated platforms: `tests/test_p5_exit.py` shows the five criteria end to end (relay, Temporal, connector worker); the browser tests cover scheduling, assisted posting and the home page's notices, but publish nothing (the e2e job runs no Temporal worker); live publishing waits on the platform apps.** P5 exit demo: approved adaptations published to three platforms (simulated in CI, live where the apps are approved) with verified ids and links; duplicates yield one post; an expired sign-in holds publications and notifies the owner; an unsupported format goes to assisted mode; post metrics shown with provenance (API test + e2e) | M | all above | the five P5 exit criteria are each shown by a test; live publishing waits on the platform apps |

## Phase 6 — Website, SEO and owned channels (task level, 2026-12-14)
Planned 2026-12-14, once the P5 exit criteria passed in tests on the simulated platforms (criterion 1 on live platforms waits on the owner's platform apps), by the owner's standing instruction to continue straight into later phases; the roadmap lets P6 run beside P5 after P4. P6 exit criteria are in DEVELOPMENT_ROADMAP.md. WhatsApp Business (OD-15) is here because it is messaging to opted-in contacts, which shares consent and suppression with email.

**Ground rules for P6.**
- **Every site change and every send is an `ActionRequest`** (`website.content_update`, `website.publish_new_page`, `email.send`, `whatsapp.broadcast`, `whatsapp.reply`, already in the catalogue) evaluated by the Action Gateway with the brand's autonomy, policies and pause switches; connectors run only with an execution token (constraint 2).
- **Protected zones are code, checked first**: checkout, cart, account, payment, legal and policy pages, theme and template code, scripts and redirects can never be changed by the product, whatever the autonomy level. A change that touches one is refused before it reaches the gateway, the connector refuses it again, and the scopes we ask for exclude them where the platform allows (Shopify: no theme or policy write scopes). A brand may add zones, never remove the defaults. Negative tests for each (P6 exit 2).
- **A site change is a versioned draft with the page as it was**: before anything is staged, the platform's current version of the page is read and stored (hash and content), so rollback restores exactly that, as its own audited `website.content_update`. Published means verified: the platform's read returns the new version and the public URL answers 200 with it (constraint 9).
- **Consent is data, checked per recipient at send time**: a contact is emailed or messaged only with a recorded opt-in for that channel and purpose (when, how, which notice); unsubscribes, hard bounces, complaints and WhatsApp opt-outs go to a suppression list that every batch reads again before it sends, so an unsubscribe takes effect before the next batch (P6 exit 4). Transactional mail is out of scope.
- **SEO numbers come only from measurement**: Search Console and GA4 (connectors from P2) and Core Web Vitals from CrUX (field) and PageSpeed Insights (lab, labelled as lab and never mixed with field). No scraped rankings (P6 exit 3).
- **Simulated first, live when access exists**: twins for WordPress, Shopify, Webflow, the email provider and the WhatsApp Cloud API (`data_realm='demo'`, badged, injectable failures). Live needs the owner's site access, an email provider account with a verified sending domain (OD-12), a Google Cloud API key for CrUX and PSI, and a WhatsApp Business Account with approved templates.
- **Docs before code**: each connector's README lists the official pages read and the date (constraint 14).

**Read 2026-12-14 (official docs).** WordPress: `wp/v2/posts` and `wp/v2/pages` with status `draft`, `pending`, `future`, `publish`; revisions and autosaves are listed and read (`/posts/<id>/revisions`, `/posts/<id>/autosaves`) but there is no restore endpoint, so rollback writes the stored version back; Application Passwords are managed under `/wp/v2/users/<id>/application-passwords` and revoked by UUID ([REST reference](https://developer.wordpress.org/rest-api/reference/), [revisions](https://developer.wordpress.org/rest-api/reference/post-revisions/), [application passwords](https://developer.wordpress.org/rest-api/using-the-rest-api/application-passwords/)). Shopify: Admin GraphQL `pageCreate` / `pageUpdate` (version 2026-10; partial updates; `redirectNewHandle`; scope `write_content` or `write_online_store_pages`) ([pageUpdate](https://shopify.dev/docs/api/admin-graphql/latest/mutations/pageUpdate)). Webflow: Data API v2 CMS items are staged (draft, not on the site) or live; `POST /collections/{id}/items/publish` publishes items, `DELETE …/items/{id}/live` unpublishes, and updating a live item also updates its staged version ([working with the CMS](https://developers.webflow.com/data/v2.0.0/docs/working-with-the-cms)). CrUX: `records:queryRecord` by origin or URL and form factor, p75 of LCP, INP and CLS over a rolling 28 days, about two days behind, updated daily around 04:00 UTC, 150 queries a minute per Google Cloud project, API key ([CrUX API](https://developer.chrome.com/docs/crux/api)). Amazon SES: USD 0.10 per 1,000 emails à la carte (plans since July 2026); with `ListManagementOptions` SES adds `List-Unsubscribe` and `List-Unsubscribe-Post` (RFC 8058 one-click) to single-recipient mail and reports unsubscribes as configuration-set events ([pricing](https://aws.amazon.com/ses/pricing/), [subscription management](https://docs.aws.amazon.com/ses/latest/DeveloperGuide/sending-email-subscription-management.html), [RFC 8058](https://rfc-editor.org/rfc/rfc8058)). WhatsApp Cloud API: `POST /<PHONE_NUMBER_ID>/messages` (Graph v26.0) returns a `wamid` when accepted, not delivered; statuses sent, delivered, read and failed arrive by webhook; a 24-hour customer service window opens and resets with each message from the user, free-form messages only inside it, approved templates outside it, and only to users who opted in ([send messages](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages), [templates](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/overview)).

**Order.** E6.1 with the CMS twins (6.2.1) first, then contacts, consent and email (E6.5), SEO (E6.3), WhatsApp (E6.6), website formats from the creative pipeline (E6.4), exit (E6.7). Real connectors follow as the owner's access arrives.

### E6.1 Site changes and protected zones
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 6.1.1 | **Built: `site` and `site_zone` (migration 0068), `mos.website.zones` (defaults as code, path patterns in `mos.core.site_paths`), `mos.website.sites`, routes under `/sites` with a protection check and the CMS's page list; zones need `governance.manage` and a recent second factor, as policies do (rather than owners only).** `site`: a brand's website, tied to a CMS integration account (or none: assisted), its base URL and verified domain, and its protected zones (`site_zone`: path patterns and resource kinds). Defaults (checkout, cart, account, payment, legal and policy pages, theme and template code, scripts, redirects) are code and cannot be removed; a brand may add zones (owner, step-up) | M | 2.5.3 | a change to each default zone is refused with `protected_zone` before the gateway (negative tests) |
| 6.1.2 | **Built: `site_change` (migration 0069, a trigger keeps its text fixed), `mos.website.changes` (draft, submit, decide), routes under `/sites/{id}/changes`; staging and publishing come with 6.1.4.** `site_change`: a versioned draft of one page or post (new or update): the target (kind, platform id, path), the proposed title, slug, body (HTML from an allowlist), excerpt, meta title and description, canonical; the page as it was (read when drafted, stored with its hash); statuses draft → in_review → approved → staged → published → verified, or failed / rolled_back; creator ≠ approver | L | 6.1.1, 4.1.x | an approved change is immutable; a newer draft supersedes it |
| 6.1.3 | **Built: `mos.website.checks` (html_allowed, links_safe, one_h1, images_alt, canonical_same_site, prohibited_terms, claims_usable, figures_from_claims; meta_lengths as a warning), offline; whether links answer is checked at publish time (6.1.4) and the sandboxed preview comes with the Studio page (6.1.5).** Change QA (deterministic): HTML allowlist (no script, iframe, style or event attributes), https links that answer, one H1, images with alt text, meta title and description lengths as warnings, canonical on the same site, claims and prohibited terms with the P4 checks; a preview rendered from our copy in a sandbox (no scripts) | M | 6.1.2, 4.4.1 | each rule has a failing test naming the field |
| 6.1.4 | **Built: migration 0070, `mos.website.publishing`, `SiteChange` workflow (relay on `website.change.queued`), `POST …/publish` and `…/rollback`. Staging and publishing happen inside one gateway execution (staging on the CMS is itself an external write); links to the site's own pages are fetched before the first send; a rollback of a new page takes it off the site (kept in the CMS as a draft).** `SiteChange` workflow: stage on the platform (draft or staged item), then `website.content_update` or `website.publish_new_page` through the gateway, publish with the execution token, verify by the platform's read and a fetch of the public URL; a failed verification or a person's request rolls back by writing the stored version as its own gateway request; every step audited | L | 6.1.3, 2.4.1 | P6 exit 1 on the twins, rollback included |
| 6.1.5 | **Built: Studio "Website" (`/o/{org}/b/{brand}/website`, in the navigation): add a site from a connected CMS account, its pages with why a protected one cannot change, protected zones (add and remove ask for a recent second factor), a draft form with only the fields the CMS takes, and a change page with its state and times, the diff, the preview in a sandboxed frame (no scripts), its checks, send for review, approve or reject (not by its writer), publish, the verified link and Roll back. `GET /sites/{id}/pages/{ref}` reads one page with its fields; `cms.fields` lists them.** Studio "Website": changes by page with their state, the diff (as it was against proposed), the preview, approve and reject, publish time, the verified link and Roll back | M | 6.1.4 | a protected page shows why it cannot change |

### E6.2 CMS connectors
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 6.2.1 | **Built: `SimulatedSite` twins and `SiteConnector` in the SDK; the conformance kit's `check_site` runs on all three.** Simulated WordPress, Shopify and Webflow: pages and posts, drafts or staged items, publish, read back, revisions, a public URL served from memory; protected resources refuse writes; injectable failures (auth expired, rate limited, lost answer) | M | 2.5.3 | the conformance kit runs on all three |
| 6.2.2 | WordPress: Application Passwords over HTTPS only (held in the vault), `wp/v2/pages` and `wp/v2/posts`, drafts then publish, read back `link` and `modified_gmt`, rollback by update with the stored version | M | 6.2.1, owner's site | a site without HTTPS is refused at connect |
| 6.2.3 | Shopify: custom app on Admin GraphQL (pinned version), pages and blog articles only (`write_online_store_pages`, `write_content`), `isPublished`; no theme, checkout or policy scopes | M | 6.2.1, owner's store | the scopes asked for are exactly these (test) |
| 6.2.4 | Webflow: Data API v2 CMS items, staged then `items/publish`, unpublish by deleting the live item; static pages read-only | M | 6.2.1, owner's site | a static page is protected |

### E6.3 SEO and site health
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 6.3.1 | **Built in part, on a simulated service: the SDK's `WebVitals` profile and `VitalsReader` (lab runs), `mos.connectors.web_vitals` (metric keys and readers of the CrUX and PageSpeed Insights answers as documented; `loadingExperience` in a PageSpeed answer is never read), the twin `simulated_web_vitals`, twelve registry KPIs (`field_lcp_p75_phone` … `lab_tbt_desktop`: field and lab, phones and desktops, each its own metric key, not additive), the account's tracked pages (`integration_account.tracked_urls`, migration 0075, at most 25), and the site's numbers under `/sites/{id}/vitals` (connect, tracked pages, lab runs). A field number is stored on the day its 28 days end, with the first and last day. The site's page in Studio shows them (field and lab in two tables; field numbers rated with Google's thresholds, read 2026-12-14 from web.dev; tracked pages and lab runs for data managers; `e2e/website-vitals.spec.ts`). Not built: the real CrUX and PageSpeed connectors (they need the product's Google Cloud API key, which reads public data, so it is the product's own secret rather than a customer's credential in the vault).** Core Web Vitals: a daily CrUX read per origin and per tracked URL (p75 LCP, INP, CLS; phone and desktop) into measurement as field data with its 28-day window; PageSpeed Insights runs on demand, labelled lab; the Google Cloud API key in the vault | M | 2.6.1 | P6 exit 3 (field and lab never mixed in one value) |
| 6.3.2 | **Built, on the twins: first the numbers for single pages. Search Console's `page_search` (one query per tracked page, filtered to it, and one for the property's days: a final day without the page is a zero) and Google Analytics' `page_traffic` (sessions that began on each page and their key events; a processed day without the page is a zero), twins `simulated_search_console` and `simulated_analytics` built on the real parsers, seven KPIs (`page_clicks`, `page_impressions`, `page_ctr`, `page_search_position`, `landing_sessions`, `landing_key_events`, `landing_key_event_rate`; never added to the site's totals or across channels), and `PUT /integrations/{id}/pages` (`data.manage`). Then (migration 0076): a data manager links a site to at most four of these accounts (`site.page_account_ids`); a change that goes live and verifies adds its page to their tracked pages and asks for the days before (`integration.backfill_requested`, run by the relay as an `IntegrationSync`, so real accounts read them in the worker); `GET /sites/{id}/changes/{change_id}/numbers` puts the 28 days before and after side by side per account (a window not wholly read is unavailable), shown on the change's page in Studio. Built on the twins; the real Search Console and Analytics accounts need the owner's Google sign-in.** Page performance: Search Console (clicks, impressions, CTR, position) and GA4 (sessions, conversions) per page from the P2 connectors, shown beside each site change as before and after with the windows stated, never as a cause | M | 2.6.5, 6.1.4 | numbers carry their source and classification |
| 6.3.3 | **Built. A finished site read (`research.site_read_finished`) starts `SiteAudit`, which audits the brand's active site at that domain from what the read stored (page outcomes, the HTML of captured pages parsed in a child process, the sitemaps' listed pages, kept since migration 0077): 4xx and unreachable pages, listed redirects, noindex, missing or duplicate titles and descriptions, missing, multiple, off-site or broken canonicals, links to pages that answered an error, no sitemap, linked pages the sitemaps do not list. Issues have a severity and stay open until a later read checks their page and no longer finds them (`site_audit`, `site_audit_issue`; `GET /sites/{id}/audits`, `/audit-issues`). The site's page in Studio shows the latest audit and its open issues, most severe first, each issue a page change can fix linking to drafting that page's change, and what the latest read found fixed (`e2e/website-audit.spec.ts`).** Technical audit from the authorized site read (P3): status codes, missing or duplicate titles and descriptions, canonicals, noindex, broken links, sitemap coverage; issues with severity; fixes only as site changes | M | 3.2.x | a re-read closes fixed issues |
| 6.3.4 | **Built in part: `d7.seo_strategist` v1 (draft, department `website_seo`, tool `guidelines.read`) with contracts `website.seo_request@1` and `website.seo_proposals@1`, its guard (pages and fields given, each once, changed, not empty, within limits of 70 for titles, 60 for meta titles, 160 for descriptions, 300 for excerpts; evidence given; a percentage or price the page does not state blocks; other numbers are flagged) and an eval set of 6 cases (2 golden, 3 edge, 1 adversarial). A person asks for proposals for a CMS site (`POST /sites/{id}/seo-suggestions`, `creative.write`). The pages are chosen then and kept with their fields as the CMS returns them: the person's pages, or those with title or description issues, then those Search Console reads, at most 10, never protected. The evidence kept with them is the audit's open issues, each page's numbers over the last 28 final days from the site's linked accounts, field Core Web Vitals, and the brand's latest top search queries (`seo_suggestion`, migration 0078). The `SeoSuggestion` workflow runs the agent and keeps its proposals with their checks' warnings. A person accepts one into a site change draft in their own name (refused with 409 `page_changed` if the page moved since) or rejects it with a note. In Studio, a site's SEO proposals page asks for them (once the agent is active) and shows each proposal with the evidence it cites. A person drafts it as a change or rejects it (`e2e/website-seo.spec.ts`). Not built: the live evaluation that would make the agent active.** Draft SEO agent: proposes on-page changes as site change drafts with evidence (Search Console queries, audit issues, CWV); eval set of at least 5 cases with one adversarial; never publishes | M | 6.3.1–6.3.3, 2.3.x | stays draft until a live evaluation passes |

### E6.4 Blog and landing pages
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 6.4.1 | Website formats in the creative pipeline (`website/blog_post`, `website/landing_page`) with their limits; an approved adaptation becomes a new-page site change. Built in part (API, 2026-12-15): `POST /sites/{id}/changes/from-content` drafts an approved adaptation whose newest QA passed as a new page (title, plain text as escaped HTML, description as meta description), one page per piece of content (`site_change.adaptation_id`). The formats keep no limits of their own: the site change's field limits apply when drafted. Studio (2026-12-15): "On the website" on the content's page drafts it and lists its pages | M | 4.2.x, 6.1.2 | QA runs both the creative and the change checks |
| 6.4.2 | Calendar: website placements link to their site change and show its state. Built 2026-12-15: `GET /content-pages` by calendar period or entry; the calendar marks each website entry with its page's state ("Page live, verified" once published), and the entry links to the change and the live page | S | 6.4.1 | the calendar marks a verified page |

### E6.5 Contacts, consent and email
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 6.5.1 | **Built: `mos.contacts`, migration 0071, `contacts.read` and `contacts.manage` (owners, admins, marketers), routes under `/brands/{b}/contacts`; addresses kept for sending with keyed hashes to find them (`MOS_CONTACT_HASH_KEY`); consent per channel decided by the newest event; CSV import with counts and the rows skipped. Not built: erasing one contact on request.** `contact` (brand-scoped; email and phone normalized, with a keyed hash for lookup; source; `data_realm`) and append-only `consent_event` (channel email or whatsapp, purpose marketing, opted in or out, the notice version, method, time); import (CSV) needs consent evidence per row, rows without it are kept but not reachable; the organization export and deletion (P1) cover them | L | 1.x | P6 exit 4 part 2: no send to a contact without a current opt-in (test) |
| 6.5.2 | **Built: `suppression` (hashes only, append-only), an opt-out suppresses the address for every brand of the organization, manual entries, the list with the brand's contact for each; reachability (`mos.contacts.service.reachable_clause`) is what sends will read before every batch (6.5.3).** Suppression list per organization: unsubscribes, hard bounces, complaints, WhatsApp opt-outs and manual entries, with the reason and source; read by every batch at send time | M | 6.5.1 | a suppressed address in a later import stays suppressed |
| 6.5.3 | **Built, with the Studio pages "Contacts" (contacts, consent, import, suppression list) and "Email" (campaigns: write, send, cancel, recipients) and the browser test `e2e/email.spec.ts`: `mos.email` (migration 0073: `email_campaign`, `email_message` unique per campaign and contact), the EmailCampaign workflow (one batch per round on the connectors pool, each committed as `sending` before it goes so a crash never sends twice), consent and suppression read again per batch, signed per-message unsubscribe links (`MOS_UNSUBSCRIBE_URL`), demo contacts for the simulated provider.** Email campaigns: an approved email (creative format `email/newsletter`), an audience of consented contacts (tags), the sending domain checked (SPF, DKIM, DMARC) before the first send, one `email.send` gateway request per campaign with its recipient count, batches through the email connector with a per-recipient idempotency key (campaign and contact), an unsubscribe link and one-click `List-Unsubscribe` / `List-Unsubscribe-Post` on every message | L | 6.5.1, 6.5.2, 2.4.1 | one email per contact per campaign across retries |
| 6.5.4 | **Built: the unsubscribe routes (`/api/v1/unsubscribe/{token}`, public, the signed token only) and the web app's page and one-click route; provider events (delivery, bounce, complaint) read with the account's sync (resource `email_events`) instead of a public webhook, recorded once each (`email_event`, migration 0074), settling `unknown` messages and suppressing hard bounces and complaints.** Unsubscribe and provider events: our own unsubscribe endpoint (signed token; one-click POST per RFC 8058 and a confirmation page), verified provider webhooks (delivery, bounce, complaint); every batch re-reads suppression first | M | 6.5.3 | P6 exit 4 part 1: an unsubscribe during a campaign keeps the contact out of every later batch (test) |
| 6.5.5 | **Built in part: batched executions in the gateway (migration 0072: one decision, one single-use execution per batch), the SDK's `Email` profile and `EmailSender` (`domain`, `send`), the connector worker's `send_batch` (a message whose outcome is unknown is never resent), the twin `simulated_email` and the kit's `check_email`. Built 2026-12-17: the Amazon SES v2 connector `amazon_ses` (connectors/amazon_ses/README.md: one `SendEmail` per recipient with our one-click unsubscribe headers, the configuration set and message tags, no client retries, unknown never resent; the 24-hour quota and send rate read before each batch; domain ready from SES's verification, Easy DKIM and custom MAIL FROM plus a DMARC TXT; events read from the configuration set's SNS-to-SQS queue and deleted once stored; both the identity and the configuration set must be tagged with the organization); `check_email` runs on it against botocore's own service model. Connecting it (2026-12-17): without a sign-in (`CapabilityProfile.deployment_access`), checked by the connector, live realm, source kind `email_provider` (migration 0103); syncs acknowledge after commit. Not yet: live numbers per campaign from the recorded events; nothing sends before the owner's AWS set-up.** Email connectors: a simulated provider (deliveries, bounces, complaints, unsubscribes, lost answers), then the provider chosen in OD-12 (recommended: Amazon SES v2 in the same AWS account, configuration set with event destinations, domain identity with Easy DKIM) | M | 6.5.3, OD-12 | the conformance kit runs on both |
| 6.5.6 | **Built in part: the provider's daily counts per campaign (sent, delivered, bounced for good and for now, complaints; entity `email_campaign`) stored by the account's sync, and four registry KPIs computed in code over their sums (`email_delivery_rate`, `email_bounce_rate`, `email_soft_bounce_rate`, `email_complaint_rate`), shown on the campaign's page. Not built: unsubscribes in measurement (they are our own link's events, not the provider's; a first-party source is needed) and clicks (messages carry no tracked links); opens are not measured.** Email numbers into measurement: delivered, bounced, complained, unsubscribed, clicks; opens labelled unreliable (privacy features load images) | S | 6.5.5, 2.6.x | each number has provenance |

### E6.6 WhatsApp Business
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 6.6.1 | Message templates: the brand's templates mirrored (name, language, category, status approved, rejected or paused), new ones submitted for Meta's approval from approved creative within the template limits (INTEGRATION_MATRIX.md) Built (API, 2026-12-15, simulated Cloud API): an approved `whatsapp/broadcast` adaptation whose newest QA passed becomes a template (text header, body, footer, quick-reply buttons; media headers and `{{` variables refused until built), submitted once through `whatsapp.template_submit` (organic_social, `actions.execute`) and the WhatsAppTemplate workflow, found by name before any resend; the `message_templates` sync mirrors every template of the account (ours and WhatsApp Manager's), its review and deletions (`whatsapp_template`, migration 0080). Studio (2026-12-15): `/whatsapp` lists each account's templates with Meta's review and submits one from an approved broadcast; `/whatsapp/{id}` shows it as a recipient would; a broadcast's Studio page lists its templates. | M | 6.5.1, 4.2.x | only approved templates can be broadcast |
| 6.6.2 | Broadcasts: `whatsapp.broadcast` to contacts with a WhatsApp opt-in, an approved template, a per-day message budget; the first broadcast on a new number always needs a person; per-recipient idempotency; statuses from webhooks | L | 6.6.1, 6.5.2 | no message to a contact without a WhatsApp opt-in (test)  Part 1 built (2026-12-15, simulated Cloud API): the connector sends a batch of approved template messages one at a time (`send_templates`, each keyed by broadcast and contact as its callback data) and reads the business's currency and messaging limit; Meta's rates in whole minor units per 1,000 delivered messages (`whatsapp_cloud/rates.py`, India in INR confirmed through 2026-12-31, half as much again after); the worker sends each batch once with no number recorded. Part 2 built (2026-12-15): `mos.whatsapp.broadcasts` and `broadcasting` (migration 0092): recipients with a WhatsApp opt-in chosen at send time, one message each; the most it can cost (every message delivered at its dearest rate, sending days paced by the messaging limit plus 30 delivery days) held through one `whatsapp.broadcast` gateway request; an agent's first broadcast on a number waits for a person; the `WhatsAppBroadcast` workflow sends batches, reading consent, the template and the limit again each time. The per-day message budget is the messaging limit Meta sets, not a setting of ours. Part 3a built (2026-12-15): Meta's status webhooks, read with the account's sync (resource `messages`, `parse.statuses`), move each message's delivery forward once (`mos.whatsapp.statuses`, migration 0093), settle a lost answer as sent, price what Meta charges by its confirmed rates only (unpriced otherwise) and opt out a customer who stopped marketing messages (131050, method `marketing_stopped`). Part 3b built (2026-12-17): the broadcast's reservation settles to what Meta charged through the ledger (`ledger.settle`, migration 0126, ADR-024), not as spend records: per budget window, what charged messages delivered there cost, plus the worst case of delivered messages without a confirmed rate (missing is not zero) and of every message still open (until the last reserved day, past every template's time-to-live); it only ever lowers, after statuses are read, when a broadcast stops, and with each read of the account's messages once the last reserved day passed (`mos.whatsapp.costs`). Part 4 built (2026-12-17): Studio pages `/whatsapp/broadcasts` and `/whatsapp/broadcasts/{id}`: write from an approved template, how many people it reaches and the most it can cost before sending, the gateway's answer, what became of the messages (sent, delivered, read, not delivered, opted out) and what it costs (held, charged so far, counted in the budgets, each with its classification), demo badged; the broadcast's API gives `cost`. |
| 6.6.3 | Inbox and replies: incoming messages by webhook into the community inbox (channel whatsapp), the 24-hour service window tracked per contact, free-form `whatsapp.reply` only inside it, a template outside it; STOP and similar words opt the contact out | M | 6.6.2, 5.6.x | a reply after the window closes is refused Built (2026-12-15, simulated Cloud API): the account's sync (resource `messages`, Meta's webhook bodies read by `parse.inbound`; the webhook route waits for 6.6.4) keeps each message once in the community inbox, one conversation per customer, the sender being the brand's contact for the number (made with `source` whatsapp and no consent; a customer Meta names only by user id is answered in WhatsApp itself); STOP and similar words (`parse.is_stop`) record an opt-out (`whatsapp_stop`) and suppress the number; `whatsapp.reply` goes through the gateway as the person, to the contact's number given to the worker for the one call, refused (409 `window_closed`) and failed at send time once 24 hours passed since the customer's newest message. Templates outside the window are broadcasts (6.6.2). |
| 6.6.4 | Connectors: a simulated Cloud API, then the Cloud API (system user token in the vault, phone number id, webhook signature `X-Hub-Signature-256` checked) | M | 6.6.2, owner's WhatsApp Business Account | the conformance kit runs on both Simulated Cloud API built for templates (2026-12-15, `simulated_whatsapp`, Meta's shapes read by `mos.connectors.whatsapp_cloud.parse`); messages and webhooks with 6.6.2 and 6.6.3. |

### E6.7 Exit
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 6.7.1 | **Built 2026-12-15: `tests/test_p6_exit.py` (4 tests; DEVELOPMENT_ROADMAP.md has what each shows).** `tests/test_p6_exit.py` shows the four criteria end to end on the twins (relay, Temporal, connector worker), and browser tests cover the Website and email screens; criteria on live sites and providers follow the owner's access | M | E6.1–E6.6 | recorded in PROJECT_STATUS.md |

## Phase 6 additions — organic growth and community visibility (task level, 2026-12-15)

Asked by the owner on 2026-12-15:
- find discussions about the company's topics in online communities (Discord, Quora and the like) and reply there;
- make SEO pages for trending topics, put them live automatically, and add them to the site's sitemaps and crawlable text files at once;
- more features of this kind, built and live.

The P6 exit criteria already pass, so these are additions, built on twins first like every phase. The ground rules stay the same:
- every reply, page and notification goes out only through the Action Gateway;
- the brand's autonomy levels decide who approves;
- no model takes a governance decision;
- the product never scrapes or browser-automates against a platform's terms (CLAUDE.md 14).

**Read 2026-12-15 (official pages unless noted).**
- **Quora** has no public API for reading or posting, and its site disallows automated fetching (its robots.txt refused our reader). So the product finds Quora questions only through a web search API (OD-04). A person posts the drafted answer and pastes its link back.
- **Discord** [Developer Policy](https://support-dev.discord.com/hc/en-us/articles/8563934450327) (effective 2024-07-08): an app must not contact users without permission (5), target users with advertising or marketing (6), automate messages to keep a server active (13), mine or scrape (20), or train AI on message content (21). An app works in a server only once installed there. So Discord means the brand's own servers, or servers whose admins install the brand's app; never a user account run by software.
- **Reddit's** Responsible Builder Policy (read through a third-party summary that quotes it; Reddit's own page is to be read when applying):
  - API access needs Reddit's approval since 2025-11-11, and commercial use needs written approval;
  - bots are registered and labelled;
  - no automated spam and no near-identical comments across subreddits;
  - 100 queries a minute per client.
- **Stack Overflow** bans answers written by generative AI. So Stack Exchange sites are for finding questions only, and a person writes the answer.
- **Web search APIs:** [Google's Custom Search JSON API](https://programmablesearchengine.googleblog.com/) no longer takes new customers and shuts down on 2027-01-01, so discovery on the open web needs another provider (OD-04).
- **Google's [spam policies](https://developers.google.com/search/docs/essentials/spam-policies):**
  - *scaled content abuse* is many pages made mainly to manipulate rankings with little value to users, however they were made, generative AI included;
  - *site reputation abuse* covers third-party content published to borrow a host's ranking signals.
- **Google indexing:**
  - the [Indexing API](https://developers.google.com/search/apis/indexing-api/v3/using-api) is only for pages with `JobPosting` or `BroadcastEvent` in a `VideoObject`;
  - the [sitemaps ping endpoint](https://developers.google.com/search/blog/2023/06/sitemaps-lastmod-ping) is gone (2023);
  - Google finds new pages through sitemaps (with `lastmod`) and links, and Search Console's API can resubmit a sitemap.
- **[IndexNow](https://www.indexnow.org/documentation)** tells Bing, Yandex, Naver, Seznam and others about new or changed URLs at once, using a key file hosted on the site. Google does not use it.
- **`llms.txt`** is a proposal ([llmstxt.org](https://llmstxt.org)). Google said no AI system uses it now, so it is kept because it costs little, not counted on.
- **[Google Trends API](https://developers.google.com/search/apis/trends)** is an alpha with early access by application.

**Order.** E6.9 first: trend pages build on the site changes, CMS twins and SEO agent that exist. Then E6.8 (discovery and drafts on twins; posting only where a platform's API allows it), then E6.10.

### E6.8 Conversations beyond the brand's own accounts
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 6.8.1 | **Built: `community_source` (migration 0108), `mos.community.sources`, routes `/community-platforms` and `/community-sources`; readers in `mos.connectors.discovery` (twins for all five platforms; no live reader yet, so a live source is refused with `no_read_connector` naming what the owner must supply). Stack Exchange never takes AI-written replies.** Communities the brand watches (`community_source` per brand): the platform (reddit, discord, stackexchange, hackernews, web), what to read (a subreddit, a server's channel where the brand's app is installed, a site's tag, search terms), and its rules as a person enters them: links allowed, brand replies welcome, AI-written replies allowed. Topics come from the brand profile, products and keywords | M | 5.6.x, 3.2.x | a source on a platform with no allowed read connector cannot be added |
| 6.8.2 | **Built on twins: `community_thread` (migration 0115), `mos.community.discovery` (`POST /community-sources/{id}/discover`, `/community-threads`), relevance and intent in code (`mos.community.relevance`, rule `topics@1`, from the source's terms, the brand's products and its profile's industry); web pages read only through the research fetcher, which refuses what robots.txt disallows. No live reader yet: Hacker News's API documentation (hn.algolia.com/api) could not be read from here (the page needs JavaScript), so it stays a twin; Reddit, Discord and the web search provider wait on the owner. The agent classifier and scheduled reads are not built.** Discovery: one read connector per platform, twins first. Reddit search and listings (after Reddit approves the app); Discord messages in channels of servers that installed the brand's app (Message Content intent); Stack Exchange search (read only); Hacker News search; a web search API (OD-04) for Quora, blogs and forums, fetching only what robots.txt allows. Each thread is kept once (text, author handle, time, link, engagement) and scored for relevance and intent: in code from the brand's topics, then an agent classifier (draft, with evals) | L | 6.8.1, OD-04 | the same thread found twice is kept once; nothing is fetched that robots.txt disallows |
| 6.8.3 | **Built: `community_draft` (migration 0117), `mos.community.drafts` and the QA checks `mos.community.reply_qa` (disclosure, near-identical to another of the brand's replies, claims usable, figures from claims, no link where none allowed, platform limit, prohibited terms, no AI words where AI replies are not allowed); `d5.community_writer@1` defined as a draft with contracts, output validation and a 5-case eval set, not run until a live eval scores 80% or more, so people write the drafts meanwhile.** Reply drafting (`d5.community_writer`, draft with evals): a helpful answer that says it is the brand, follows the community's rules (no link where links are not allowed), uses only approved claims. QA checks: the disclosure is there, the text is not near-identical to another reply of the brand's, the claims, the tone | M | 6.8.2, 4.4.x | a draft without the disclosure fails QA |
| 6.8.4 | **Built on the Reddit and Discord twins: `community.external_reply` (catalogue, `routine_only`; gateway `Facts.refusals` for the community's rules), `community_external_reply` (migration 0118), `mos.community.external` (approve by someone other than the writer, post through the gateway and read back, once per thread; agent requests by autonomy with the routine rule; "post it yourself" with the pasted link for Stack Exchange, Hacker News and the web). No posting through a real platform yet.** Posting: a new action type `community.external_reply` (public-facing) goes through the gateway to platforms whose API allows it: Reddit once approved, and Discord in servers that installed the app. Quora, Stack Exchange and blogs are "post it yourself": a person copies the draft, posts it and pastes the link, which the product records. Below L4 every reply needs approval. At L4 a reply is routine only in a source a person marked "replies welcome", with QA passed, at most a set number per source per day and once per thread. It is never routine in a source whose rules forbid brand or AI-written replies | M | 6.8.3 | a reply to a source marked "no AI-written replies" is refused at every level |
| 6.8.5 | **Built in part on the twins: the posting twins' `reply_metrics` sync (Reddit score and answers, Discord reactions as the score) is stored by measurement as lifetime observations of entity `community_reply`; KPIs `reply_score@1` and `reply_answers@1`; `GET /external-replies/{id}/numbers` names the data source and the stored responses. Not done: referral visits from UTM-tagged links (needs GA4 sessions by `utm_content`).** Outcomes: each posted reply's votes and answers (where the platform reports them), and referral visits from links tagged with UTM where links are allowed, into measurement | S | 6.8.4 | a reply's numbers name their source |
| 6.8.6 | **Built: `apps/web/app/o/[org]/b/[brand]/conversations` (nav "Conversations" after Community): communities watched with their rules, Read now, found threads with score, intent, why and demo badge, Dismiss, drafts with their check findings in plain words, Approve (hidden for the draft's own writer), Post now, "I posted it" with the link, and each posted reply's numbers from measurement; `e2e/conversations.spec.ts`.** Studio "Conversations": found threads with their scores, drafts, approvals, posted replies and their numbers | M | 6.8.4 | browser test: draft, approve, post on a twin |

### E6.9 Trending-topic pages, live fast
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 6.9.1 | Trend signals, scored in code:<br>- the site's rising Search Console queries (week over week, from stored numbers);<br>- Wikipedia page views for the brand's topics (public API);<br>- Google Trends once access is granted;<br>- the brand's own searches and bookings through the orders source (OD-19).<br>The opportunity engine (E3.3) gains a "trending topic" kind with its evidence. Part 1 built (2026-12-15): `mos.measurement.search_trends` (methodology `search-trend@1`: the newest two complete weeks of one Search Console source; rising = listed all 14 days, at least 100 impressions in the newer week and +50%; emerging = listed all of the newer week and none of the week before, growth unavailable; listed on some days of the week before = no signal; branded queries left out), `trend_signal` and `mos.research.trends` (kept once per window, detected after each query sync and on request, dismissed with a reason), `mos.opportunities.trends` (a person makes a `trend` opportunity: the signal becomes a research source and a finding it links). Not built yet: Wikipedia page views, Google Trends, orders | M | 3.3.x, 6.3.2 | a trend names the numbers it rests on, and missing numbers are never zero |
| 6.9.2 | **Part 2 built (2026-12-17, CMS twins): `mos.website.trend_flow`. A person starts a page for a `trend` opportunity (new or accepted; it becomes planned) on one of the brand's sites: code plans a `website/blog_post` calendar entry (KPI `page_clicks` unless given) and drafts its brief from the trend (the search as topic and key message, the trend's numbers in the notes). `trend_page` (migration 0105) keeps the entry, site and starter; its stage is read from the brief, master content, blog post and site change, never stored. "Go on" does the next step that needs no decision, as the person asking: sends the brief for review, asks for master content (the copywriter, given the search in the brief), asks for the blog post, drafts the page and sends it for review (its checks run), queues an approved page to publish through the gateway; every approval stays a person's (409 `waiting`). `POST/GET …/opportunities/{id}/trend-page`, `…/trend-page/proceed`, `GET …/trend-pages`. Not built: a dedicated SEO writer agent (the copywriter writes it).** From trend to page: the opportunity becomes a brief, then master content (SEO writer), then a `website/blog_post` adaptation. Before it may go out:<br>- it is not a near-duplicate of a page the site already has (similarity over the stored site read);<br>- no other page of the site already ranks for its main query (cannibalization);<br>- its facts have sources;<br>- the site is within its daily quota of new trend pages (default 3), against scaled content abuse.<br>Part 1 built (2026-12-15): the path is the existing pipeline (a calendar entry planning the trend opportunity, its brief, master content and website blog post, then `from-content`); a new page whose content's entry plans a `trend` opportunity runs three more change checks (`mos.website.trend_pages` gathers what they read): `not_near_duplicate@1` (at most half of its 5-word phrases on any one page of the newest site read or another page made for the site, the page named; an unread site fails), `not_cannibalizing@1` (the site's average position for the search over the trend's newer week must be worse than 10; unknown fails), `trend_quota@1` (fewer than 3 trend pages asked to publish in 24 hours). Facts with sources: the existing `figures_from_claims` check. Not built yet: an agent that writes the page without a person planning it | M | 6.9.1, 6.4.1 | a near-duplicate of an existing page is refused with the page it repeats |
| 6.9.3 | **Part 1 built (2026-12-17, CMS twins): after each approval of a trend page's brief, content or blog post, `trend_flow.after_approval` does the steps that follow in the starter's name (in a savepoint; a refusal is audited as `website.trend_page_held`). A page in review whose checks passed is asked to go live in the name of `d7.seo_strategist@2` (delegated `website.publish_new_page`; draft until its live eval) when the brand's level is at least L2 (`publishing.request_live`, `site_change.requested_by_agent`, migration 0106): routine (a new blog post whose checks passed, quota included) goes out at L4, L2 and L3 wait for an approval, L1 waits in review. Over the quota the page waits (`over_quota`) and is drafted again on request. Part 2 built: a live trend page whose trend was not found again for a window ending after it went live and that every Search Console account reading it counted no clicks for in the 28 days after (`trend_flow.faded`; unread days are unknown, not zero) is shown as `faded`, proposed to a person for a rewrite or `noindex` in the CMS (the product never writes robots rules).** Auto-live: `website.publish_new_page` for a blog post is already routine at L4 (AUTONOMY_POLICY), so with QA passed and within the quota a brand at L4 gets trend pages live without a person; at L1 to L3 they wait for approval. A trend page whose trend faded and that got no clicks for a set number of days is proposed for an update or `noindex` | M | 6.9.2, 6.1.x | at L4 a page in quota goes live and is verified; the next one over quota waits |
| 6.9.4 | **Part 1 built (2026-12-17, CMS twins): a new page counts as published only once the CMS's own sitemap, read back by the connector worker in the same execution (`read_sitemap`, `mos.connectors.sitemaps`, parsed with defusedxml), lists it with a `lastmod` no more than a day before the send; otherwise it is not verified and rolled back at once. Where the CMS can serve `llms.txt` and no protected zone covers it, the publish asks for the page in it (`llms_txt` in the payload) in the same execution; the outcome (listed or not) is on the `website.change.published` event and never blocks the page. Part 2 built (2026-12-17, twins): in the same attempt, as the person who asked to publish, `website.sitemap_submit` per linked Search Console account (`sitemaps.submit`, verified by `sitemaps.get`; sign-in scope now `webmasters`) and `website.indexnow_notify` on the CMS account (the site's key `site.indexnow_key` served at `/<key>.txt`, sent through the real IndexNow client to a twin endpoint), each through the gateway with its key, opening no approval; every step is a `site_change_follow_up` (done, failed, skipped, held, with the reason; migration 0095) and `GET …/changes/{id}/follow-ups`; a failed or held one never undoes the page and is not retried.** Found at once: in the same execution that publishes the page and verifies it:<br>- the CMS's sitemap is read back with the page listed and its `lastmod` (WordPress core, Shopify and Webflow sitemaps list new pages themselves);<br>- Search Console resubmits the sitemap;<br>- IndexNow is told the URL (its key file served on the site);<br>- the site's `llms.txt` gains the page where the CMS can serve it.<br>`robots.txt` keeps its `Sitemap:` line but is a protected zone, so the product never changes its rules | M | 6.9.3, 6.2.x | a page missing from the sitemap read back is not "published" |
| 6.9.5 | **Built: web page Trends (nav and Studio), with evidence, numbers, opportunity, page and "go on" actions; browser test on the WordPress twin.** Studio "Trends": trends with their evidence, the pages made from them, their state and their numbers | M | 6.9.4 | browser test: a trend becomes a live page on a twin |

### E6.10 More organic growth tools
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 6.10.1 | **Built (2026-12-17, CMS twins): `mos.website.links` proposes, in code, links to a new page once it is published and verified (in the same attempt, and again on request) from live pages of the same site that are not protected, do not link to it yet, share a term of its titles, headings or descriptions and hold a phrase of its title or headings verbatim outside links and headings; at most 5 open per page; each `site_link_proposal` (migration 0099) names its source page and anchor text. A person drafts one as a site change of the source page (re-read: anchor still there, no link yet, zones, no other open change), reviewed and published through the gateway like any other; `GET/POST …/changes/{id}/link-proposals`, `…/{n}/draft`, `…/{n}/dismiss`.** Internal links: once a page is live, the SEO agent proposes links to it from related pages, as site changes that respect protected zones | M | 6.9.4, 6.3.4 | a proposed link names its source page and anchor text |
| 6.10.2 | **Built (2026-12-17): `mos.measurement.page_declines` (methodology `page-decline@1`: per Search Console source, the newest 28 days of page numbers against the 28 before, only when every day of both was read; lost clicks = at least 20 before and -25% or worse; lost position = at least 100 impressions before and 2.0 places worse or more), `page_refresh_signal` (migration 0183) and `mos.research.refreshes` (kept once per page and window with both windows' `MetricValue`s, detected after each page sync and on request, dismissed with a reason), `mos.opportunities.refreshes` (a person makes a `refresh` opportunity: the proposal becomes a research source and a finding whose summary is the before and after numbers). Not built yet: Studio view, the SEO agent drafting the refreshed page.** Content refresh: a page that lost clicks or position over 28 days, from stored Search Console numbers, gets a refresh proposal | M | 6.3.2, 6.3.4 | the proposal shows the before and after numbers it rests on |
| 6.10.3 | Cannibalization and gaps: queries where two of the site's pages compete, and queries with impressions but no fitting page, become opportunities | M | 6.3.2, 3.3.x | each names its queries and pages |
| 6.10.4 | **Built (2026-12-17, CMS twins): `mos.website.structured_data` builds a new page's JSON-LD in code (an `Article` for a blog post with headline, description, url, `datePublished` with its zone from when a person asked to publish, the brand as author and publisher; a `BreadcrumbList` from Home to the page; the brand's `Organization`), checks it against the properties schema.org's types expect and Google's Article, Breadcrumb and Organization pages name (read 2026-12-17; our required set is documented in the module), and sends it as `structured_data` in the `website.publish_new_page` payload where the CMS serves it in its head (`Website.structured_data`; the twins do). Invalid JSON-LD fails the change before it is sent.** Structured data: JSON-LD for new pages (`Article`, `BreadcrumbList`, `Organization`), checked against schema.org types before publishing | S | 6.9.4 | invalid JSON-LD blocks the page |
| 6.10.5 | **Built (2026-12-17, twins): `mos.community.mentions` reads the found threads (6.8.2) on request for the brand's name or an active site's domain; a thread with no link to the brand's sites in the text read becomes a `brand_mention` (migration 0116), kept once per thread, with an outreach draft written in code. Nothing is sent: a person edits it, sends it themselves and marks it contacted, linked or dismissed. `POST …/brand-mentions/find`, `GET …/brand-mentions`, `PUT …/{id}/draft`, `POST …/{id}/status`.** Unlinked brand mentions: mentions found by discovery (6.8.2) that do not link to the brand become outreach drafts for a person; no automated email to third parties | S | 6.8.2 | a draft never sends itself |

## Phase 7 — Paid & commercial (task level, 2026-12-15)
Planned 2026-12-15, once the P6 exit criteria passed in tests on the twins (live sites, the email provider and WhatsApp wait on the owner's access), by the owner's standing instruction to continue straight into later phases. P7 exit criteria are in DEVELOPMENT_ROADMAP.md. The first ad platforms follow OD-05 (India first, most prominent channels first): Meta (Facebook and Instagram) and Google Ads (Search and YouTube); LinkedIn Ads come after them and TikTok Ads stay out while TikTok is unavailable in India (OD-17).

**Ground rules for P7.**
- **Money is integers**: every amount is integer minor units with an ISO 4217 currency (constraint 11). Platform amounts are converted at the connector boundary by the currency's exponent, never through a float: Google's micros exactly (a remainder below one minor unit is kept in the raw payload and rounded up only where a worst case is computed), Meta's numeric strings with `Decimal`. A budget has one currency and only reserves amounts in it; there is no exchange rate in governance, and totals in different currencies are shown side by side, never added (OD-18).
- **Reserve the worst case before anything can spend**: every spending action (`ads.create_campaign`, `ads.budget_change`, `experiment.start`, `whatsapp.broadcast`) carries the most the platform could charge for what will be sent, computed in code from the payload and the platform's documented rules (Google: up to twice an average daily budget on one day and no more than 30.4 times it in a month; a total budget is its total). The gateway's budget step (step 6) inserts a `budget_reservation` in a serializable transaction that checks `Σ committed + Σ held + new ≤ limit` for every enclosing budget (organization, brand, channel, campaign and experiment budgets, by day, month, quarter or year) and retries on a serialization failure. A hold is committed when the execution succeeds, released when it fails or is cancelled, and expires if it is never executed (P7 exit 1).
- **The platform caps too**: every campaign we create carries a platform-side limit no higher than its reservation (Meta: the campaign's `spend_cap`, or a lifetime budget with an end time; Google: a campaign total budget where the campaign type takes one, otherwise a daily budget whose month is reserved at 30.4 times), so a ledger fault cannot spend past what was reserved.
- **Budgets are set by people only**: ceilings are raised by owners with a recent second factor, never by an agent at any autonomy level; hard budgets cannot be exceeded by any approval; protected budgets cannot be reallocated (SECURITY_AND_GOVERNANCE.md). Reallocation within ceilings follows AUTONOMY_POLICY.md (±20% per campaign per 24 h, ±10% of a channel's monthly budget per week).
- **Spend has three kinds**: committed (what our executed reservations allow), estimated (the platform's figures for days still open) and confirmed (a day's figures once the platform stops restating it). Only `measurement` writes spend observations (constraint 5); a day stays provisional until confirmed; a platform day is a day in the ad account's time zone and is counted in the budget period that contains its date.
- **Every ad decision is a record**: launch, scale, revise, pause or stop carries its rationale, the observation and calculation ids it relied on, and the expected outcome (KPI, direction, size, window); after the window, code fills in the observed outcome with its classification (P7 exit 3). Agents only propose. The first spend on a new ad account always needs a person (AUTONOMY_POLICY.md).
- **No sums across platforms**: platform-reported conversions stay per platform and are labelled `platform_reported`; totals come only from first-party orders and conversions, deduplicated by their key. Every attribution view names its model, window and limitations; attributed and incremental revenue are separate KPIs, and incremental needs an experiment (P8) (P7 exit 4).
- **The emergency pause stops spend first**: a pause already denies every new action at the gateway's first step; P7 measures it under 5 seconds and adds an option to pause the platform campaigns too, as `ads.pause` requests that the gateway lets through under a pause because they only stop spending (P7 exit 5).
- **Simulated first, live when access exists**: twins for Meta Ads and Google Ads (`data_realm='demo'`, badged) spend on a simulated clock within each platform's documented limits, restate recent days, and inject discrepancies, lost answers, rate limits and expired sign-ins. Live needs a Meta app with Marketing API access (`ads_management`, `ads_read`, app review and business verification), a Google Ads developer token with Basic or Standard access under a manager account, and the owner's ad accounts.
- **Docs before code**: each connector's README lists the official pages read and the date (constraint 14).

**Read 2026-12-15 (official docs).** Meta Marketing API (Graph v26.0): a campaign is created with `POST /act_{ad_account_id}/campaigns`; `special_ad_categories` is required (`[]` or `NONE` when none applies); `objective` takes the outcome objectives (`OUTCOME_TRAFFIC`, `OUTCOME_SALES`, `OUTCOME_LEADS`, `OUTCOME_AWARENESS`, `OUTCOME_ENGAGEMENT`, `OUTCOME_APP_PROMOTION`); `status` is `ACTIVE` or `PAUSED` at creation; a budget is set on the campaign or on its ad sets, not both; the campaign's `spend_cap` is in the currency's subunit (at least about USD 100; `922337203685478` removes it); `status=PAUSED` pauses it and its ad sets and ads show `CAMPAIGN_PAUSED`; `execution_options=["validate_only"]` checks a change without making it; errors 613 and 80004 are rate limits and 190 an invalid token ([campaign](https://developers.facebook.com/docs/graph-api/reference/adcampaigngroup/)). An ad set takes `daily_budget` (only when it runs more than 24 hours) or `lifetime_budget` (which needs `end_time`) and reports `budget_remaining` ([ad set](https://developers.facebook.com/documentation/ads-commerce/marketing-api/reference/ad-campaign)). An ad account has `currency`, `timezone_name`, `amount_spent`, `spend_cap` (`"0"` is none) and `account_status` (1 active, 2 disabled, 3 unsettled, 7 pending risk review, 9 in grace period, 101 closed…) ([ad account](https://developers.facebook.com/documentation/ads-commerce/marketing-api/reference/ad-account)). Insights are read per account, campaign, ad set or ad (`/{id}/insights`), numbers as strings (`"spend": "5339.5"`) ([insights](https://developers.facebook.com/documentation/ads-commerce/marketing-api/insights.md)). Not stated on the pages read, to settle before 7.2.2: the unit of `daily_budget` and `lifetime_budget` (the account page gives `spend_cap` in cents when read but in whole units when written), how long Insights restate a day, and how far a day's delivery may exceed a daily budget. Google Ads API: a budget is a `CampaignBudget` made with `CampaignBudgetService.MutateCampaignBudgets`: `amount_micros` with period `DAILY` (an average daily budget), or `total_amount_micros` with period `CUSTOM_PERIOD` (a campaign total budget: not shared, the campaign needs a start and end time, for Demand Gen, Performance Max, Search, Standard Shopping and YouTube campaigns); `explicitly_shared` is true unless set false; a campaign's budget type cannot change after it is created ([create budgets](https://developers.google.com/google-ads/api/docs/campaigns/budgets/create-budgets)). Google Ads Help: "On a given day, your campaign might spend up to twice your average daily budget", and "you will have spent no more than 30.4 times your average daily budget" in a month ([overdelivery](https://support.google.com/google-ads/answer/1704443)).

**Order.** E7.1 first (the ledger unblocks every spending action), then the ads twins (7.2.1), campaigns with decision records and the emergency pause (E7.4, E7.8), spend reconciliation (E7.5), WhatsApp broadcasts (6.6.2, now that a broadcast can reserve its cost), hero content (E7.3), first-party conversions and attribution (E7.6), commercial dashboards (E7.7), exit (E7.9). Real connectors follow as the owner's access arrives.

### E7.1 Budget ledger
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 7.1.1 | **Built: `mos.budget` (its own import layer, below governance, whose budget step will call it), `budget` and `budget_revision` (migration 0082), `mos.budget.periods` (the windows of each period, cut to the budget's days), routes under `/orgs/{o}/budgets`. Budgets name a planning campaign for now; ad campaigns and experiments join them with their tables. Studio "Budgets" page built with held, committed and remaining amounts (budget list, make a budget, a budget's periods, reservations and history); estimated and confirmed amounts join it with 7.1.3.** `budget` (organization, brand or none, channel or none, campaign or experiment or none; period day, month, quarter or year with its time zone, or a campaign's dates; `limit_minor`, currency, hard, protected) and its change history; owners raise a limit with a recent second factor, `governance.manage` lowers one; every change audited; routes under `/budgets` and a Studio "Budgets" page with held, committed, estimated, confirmed and remaining amounts | M | 2.4.1, 1.2.8 | nobody but an owner with a second factor raises a limit; no agent can change one (tests) |
| 7.1.2 | **Built: `budget_reservation` (migration 0083), `mos.budget.exposure` (a spend states the most it can cost, `payload.spend`) and `mos.budget.ledger` (enclosing budgets locked in id order, ADR-022; holds per budget and window; commit at execution, release on failure, rejection or expiry); the gateway's budget step gives `spend_unknown`, `no_budget`, `budget_exceeded` or, past a soft budget, `over_soft_budget`. Tests: `tests/test_budget_reservations.py` (concurrent spends; 40 random examples with Hypothesis). A budget change replaces the campaign's earlier reservations from a day (`payload.spend.replaces_from`, migration 0089, 7.4.3): they count only their days before it, and until the platform says the change ran the campaign counts the larger of it running and not; a change that keeps a day of the old budget is committed only before the next day (`tests/test_budget_replaces.py`: day-by-day oracle over 300 random campaigns, 60 random sequences of launches, changes, runs and failures).** `budget_reservation` (budget, action request, amount, held → committed, released or expired, `expires_at`) and the gateway's budget step: the worst case computed in code per action type and platform (`mos.budget.worst_case`), one serializable transaction over every enclosing budget, retried on conflict; the gateway's `budget_reserved` fact comes from it, so spending actions stop being refused outright; executions commit or release their hold | L | 7.1.1 | P7 exit 1: property-based and concurrent tests never exceed an enclosing budget |
| 7.1.3 | **Built: `spend_record` (migration 0084; one row per ad account, campaign and day, estimated until the day is older than the source's settlement days, then confirmed), `mos.budget.spend.record` (called by every `campaign_spend` sync through `SyncResult.ad_spend`), `budget_reservation.campaign_ref` (from a campaign change's payload, or the platform's answer once a new campaign is made), `ledger.use` (per campaign the larger of reserved and spent, plus spend nothing reserved; the gateway's check and every budget read use it), `GET /budgets/{id}/spend`, and the Studio budget page's spend (By period, Ad campaigns). There is no `committed` kind: commitments stay in `budget_reservation`.** Spend in the ledger: `spend_record` (ad account, day, amount, kind committed, estimated or confirmed, source sync run) linked to budgets; remaining = limit − the larger of committed and confirmed, with the times each was read; a confirmed day replaces its estimate, never adds to it | M | 7.1.2, 2.6.x | a restated day changes the total once (test) |

### E7.2 Ads connectors
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 7.2.1 | **Built: `mos.connectors.ads` (exposure of a budget, payload readers, the reservation check), readers `meta_ads/parse.py` and `google_ads/parse.py`, twins in `connectors/simulated/ads.py`, sync resource `campaign_spend` (entity `ad_campaign`), `tests/test_ads_twins.py`. Not yet known from the docs: how many days each platform restates (the twins restate three).** The SDK's `Ads` profile (`AdsConnector`: account, campaigns, create paused, activate, set budget, pause, read spend by day, `find_made`) and twins `simulated_meta_ads` and `simulated_google_ads`: Meta's and Google's shapes read by the real parsers, spend on a simulated clock within the documented limits, restated recent days, injectable discrepancies, lost answers, rate limits (Meta 613 and 80004) and expired sign-ins; the conformance kit's `check_ads` | M | 2.5.3, 7.1.2 | the kit runs on both twins |
| 7.2.2 | Meta Marketing API: the owner's Business Manager system user (token in the vault), campaigns created paused with a `spend_cap`, then activated once read back; daily Insights per campaign; amounts in each currency's exponent | M | 7.2.1, Meta app access | amounts parse without floats for every supported currency (tests) |
| 7.2.3 | Google Ads API: developer token and OAuth (manager account as `login-customer-id`), non-shared budgets, campaigns created paused, `metrics.cost_micros` by `segments.date` | M | 7.2.1, developer token | micros convert exactly (tests) |
| 7.2.4 | LinkedIn Ads (later, wave D); TikTok Ads not for India (OD-05) | M | 7.2.1 | the kit runs |

### E7.3 Hero content
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 7.3.1 | **Built: `mos.measurement.baselines` (`post_baseline@1`, KPI_REGISTRY.md "Post baselines"): the caller passes its verified posts; baselines per channel, format, audience (observation dimension `audience`) and realm over the trailing 90 days; percentile (mid-rank) and robust z-score (1.4826 × MAD) per post KPI as `MetricValue`s, never stored; fewer than 20 posts, a zero MAD or a missing number are unavailable with the reason (`tests/test_post_baselines.py`). The post twins now have about one post in eight take off (three times the engagements and clicks).** Baselines in `measurement`: per brand, channel and format (and audience where the platform reports it), the trailing 90 days of verified posts' KPIs; each post's percentile and robust z-score (median and MAD) against its baseline; fewer than 20 posts is `unavailable` with the reason | M | 5.5.x | missing is never zero; a thin baseline is unavailable (tests) |
| 7.3.2 | **Built: `mos.publishing.hero` (`hero_score@1`, KPI_REGISTRY.md "Hero score") and `hero_score` (migration 0182): components with weights (performance 45, clicks 15, conversions 10 (missing until 7.6; left out, never zero), automatic checks 10, brand review 10, asset quality 10), the score the weighted mean of those with a value with its coverage; a candidate at robust z ≥ 2 on engagement rate with no failed check; every row computed again from its stored inputs (`tests/test_hero_posts.py`). `GET /brands/{b}/hero-posts`, `POST …/hero-posts/refresh`. Studio: Analytics › "Posts doing better than usual" (no new navigation entry), each post with why in plain words and the term on hover, the components and weights, and "Start an ad from this post" (the Ads draft form with its creative chosen, 7.4.1). Not yet: scoring on a schedule (a person presses "Check posts now").** Hero score `hero_score@1` in code: performance against the baseline, commercial intent (clicks to product or landing pages, first-party conversions where known), brand fit (QA and brand review passed) and asset quality, each shown with its weight; a Studio list of hero candidates with why | S | 7.3.1 | the score is reproduced from stored inputs (test) |

### E7.4 Paid campaigns
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 7.4.1 | **Built in part: `mos.ads` (its own module beside publishing), `ad_campaign` and `ad_decision` (migration 0085), drafts from an approved adaptation with the launch decision and policy checks (ad account active as the platform reports it, creative approved, its newest QA passed, first day not past), routes under `/brands/{b}/ad-campaigns`. `ad_group` and `advertisement` built with 7.4.2 part 2 (migration 0180). Drafts from a hero post: the hero posts list links to the Ads draft form with the post's creative chosen and a hypothesis written (`/ads?from_post=<publication>`; the draft itself is the same `ads.campaigns.draft`).** `ad_campaign`, `ad_group`, `advertisement` (ad account, platform ids, objective, budget, schedule, status, creative refs) and `ad_decision` (kind, rationale, data refs, expected outcome, observed outcome, status); a draft campaign from a hero post or an approved adaptation with its objective, hypothesis, KPI, test budget, audience and schedule; creative and ad policy checks | L | 7.1.2, 7.2.1, 4.4.x | a decision without rationale, data refs or an expected outcome is refused (422) |
| 7.4.2 | **Built in part: `mos.ads.launch` and the `AdCampaign` workflow (migration 0086). A person launches a draft whose checks pass; the gateway decides as that person with the worst case held; the twins make it paused, read it back, turn it on, and the worker verifies it. A lost answer is found by reading the ad account for its tag before any retry and settled from the read (`governance.execution.settle`), so its hold is never held twice; the worker also reads first (`reconcile`). Refusals leave a draft (the launch decision kept as rejected or failed, a new one proposed). `learning_until` is the first day plus `Ads.learning_days` (7 on both twins); `changeable` refuses anything but a pause until then. An agent's first spend on an ad account waits for a person (`first_spend`, test). Part 2 built: the launch makes the campaign's ad group (Meta ad set, Google ad group) with the draft's audience in the product's own shape, mapped per platform and refused where the platform does not take it (422 `audience_not_offered`), and its ad from the approved adaptation (text, `destination_url`, stored images uploaded first: Meta hashes, Google assets), all paused, read back and turned on in the same `ads.create_campaign`; `ad_group` and `advertisement` store what the platform reads back (`mos.ads.groups`). Built for Meta `OUTCOME_TRAFFIC`/`OUTCOME_AWARENESS` and Google `SEARCH` (ad group only). Not yet: Google ads (responsive search ads need headlines and descriptions no approved format holds), Meta video ads; the twins' campaigns still spend per campaign.** Launch: `ads.create_campaign` through the gateway with its worst case reserved, the `AdCampaign` workflow (created paused, read back, activated, verified; a lost answer found before any retry); a learning period per platform during which changes other than a pause are refused (409 `learning_period`) | L | 7.4.1 | the first spend on a new ad account needs a person (test) |
| 7.4.3 | **Built in part: pausing and resuming a running campaign as decisions (`mos.ads.decisions`, migration 0088, the AdDecision workflow; new action type `ads.resume`, which states no new spend because the launch's reservation still holds the campaign's days), each read back on the platform, with `executed_at` and `evaluate_after`; pause and resume are allowed while the platform learns. Observed outcomes built: `mos.ads.outcomes` fills in each executed decision's outcome once its days are over and settled (the AdOutcomes workflow, started by the relay on `budget.spend_read` after every read of the ad account's spend), from `mos.measurement.ads` (the registry's formula over the campaign's own days; a sum needs every day, a ratio says how many it had), with the change against as many days before (cut at the first day), whether it met what was expected, and its classification; missing numbers, a zero base or no days before give `unavailable` with the reason and `met` null. Budget changes built: `ads.budget_change` as a decision (not while the platform learns), its payload written from the platform's rules, its reservation replacing the launch's from tomorrow (a new total: from the first day; `spend.replaces_from`, 7.1.2), `payload.budget.change_percent` for policy rules, a lost answer read before anything is sent again, a lapsed hold failing it (`tests/test_ad_budget_changes.py`). The routine rule for agents built with 7.4.4 (`mos.governance.routine`: at most 20% per campaign per 24 hours, every change in the window counting in full). Creative and audience changes built: `ads.creative_swap` (a new ad with other approved creative, QA passed, in the campaign's ad group, made paused, read back and turned on, then the old ad paused and named as replaced: Meta's creatives take no new content once made) and `ads.audience_change` (the ad group's whole audience, refused where the platform does not take it) as decisions, not while the platform learns, stating no new spend (like a resume), read back on the platform and stored as read; a lost answer is asked again and the worker reads first (`tests/test_ad_creative_audience.py`). Google swaps are refused (`ads_not_built`) until Google ads are. Not yet: the approved audience library for agents' routine audience changes.** Changes as decisions: `ads.budget_change` (thresholds computed in code), `ads.pause`, `ads.creative_swap`, `ads.audience_change`; after each decision's window, the observed outcome filled in from measurement with its classification | M | 7.4.2, 2.6.x | P7 exit 3 |
| 7.4.4 | **Built as a draft (live eval pending: the API refused for credit balance on 2026-12-17): `d8.media_buyer@1` with read-only tools (spend by day, a KPI over recent days, decisions and outcomes, budgets and use) proposes pauses, resumes and budget changes as `ad_decision` rows `proposed` by the agent, from an `ad_review` a person asks for (the AdReview workflow); its checks block a kind the campaign does not allow and any data ref it did not read; a person approves (asked of the gateway as that person) or rejects each (`tests/test_ad_reviews.py`). Eval set of 6 cases, one adversarial.** Draft paid media agent (D8): proposes decisions with evidence as drafts; eval set of at least 5 cases with one adversarial | M | 7.4.3, 2.3.x | stays draft until a live evaluation passes; never executes |
| 7.4.5 | **Built in part: Studio "Ads" (`ads/` and `ads/[campaign]`): campaigns listed, a draft from approved creative with its launch decision, its checks, launch and cancel, spend by day with its kind (estimated or confirmed) and the demo badge (`GET /ad-campaigns/{id}/spend`), every decision with its expected and observed outcome (met or unavailable, with its classification), and the decide form (pause, resume, a new budget, new creative, a new audience; only a pause or a resume while the platform learns); each campaign's ad groups ("Ad group 1", the platform's term on hover: Meta ad set, Google ad group) and ads as the platform read them back: who sees it in plain words (places and languages by name, ages, genders, interests), each ad's images (thumbnails from the asset versions), its creative's words, its status and what replaced it; "Change the creative" and "Change who sees it" in the decide form only where the product made the ad or ad group and after the learning period (said in plain words), interests kept as they are; each such decision says what it changed (new creative against the old, new audience against the old) with its expected and observed outcome. e2e: a Meta traffic campaign with an ad group and an ad from licensed images, its creative and audience changed after learning (`tests/e2e_ads.py learned`). Not yet: editing interests in Studio (needs Meta's Targeting Search). Approving or rejecting decisions the paid media agent proposes built with 7.4.4: the campaign page lists its waiting suggestions (with its confidence and the checks' warnings in plain words) with Approve (asked of the gateway as you) and Reject (an optional note); a suggestion made before the campaign changed can only be rejected. The gateway's own approvals are on the Approvals page.** Studio "Ads": campaigns with spend (and its kind), decisions and their outcomes, approve and reject, pause | M | 7.4.3 | numbers show their classification |

### E7.5 Spend reconciliation
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 7.5.1 | **Built on the ads twins: `mos.ads.spend_checks` and the `SpendCheck` workflow (relay `budget.spend_read`), `spend_check` and `spend_alert_threshold` (migration 0090). Each day a read recorded is checked per campaign against the most its reservations allowed that day (`ledger.weigh`, budget changes replacing from their day) and over all its days so far (a total or a month); a campaign never reserved for is allowed nothing; days up to the account's connection are not checked. Past the threshold (amount and percent, per currency; one unit and 1% by default) one alert per account and day: audited, `ads.spend_discrepancy` on the brand's stream, on the brand's home and the Ads page until a person acknowledges it. Spend observations were already in measurement (`spend`, provisional until settled, 7.2.1). Not yet: an email notice, the thresholds in the Studio.** Daily per ad account and day: what we committed against what the platform reports (estimated, then confirmed); spend observations into measurement (`ad_spend`, provisional until confirmed); a difference above the organization's threshold (amount and percent) raises one alert (Home, notification, audit) per account and day | M | 7.1.3, 7.2.1 | P7 exit 2 on an injected discrepancy |
| 7.5.2 | **Built on the ads twins: `mos.ads.budget_stops`, `budget_stop` (migration 0091) and the `BudgetStop` workflow (relay `ads.budget_reached`). After each read's spend checks, an active hard budget whose window today the platforms' reported spend reached (estimated or confirmed) is reached once per window and budget version (audited, on the event stream); every active campaign under it that may still spend in the window is paused as the budget itself (requester type `budget`, safety actions only, like a pause), read back paused; campaigns made in the ad account count but are not paused. While it is in force a campaign under it is not resumed (409 `budget_reached`) until the owner changes the budget. `GET /budget-stops`; the brand's home lists a budget in force until it is raised, and the budget's page shows each time it was reached and what it paused. Not yet: an email notice.** A hard budget reached by estimated or confirmed spend pauses the campaigns under it (`ads.pause`) and alerts | S | 7.5.1, 7.8.1 | twin overdelivery stops at the budget (test) |

### E7.6 Conversions, orders and attribution
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 7.6.1 | **Built in part (2026-12-17): `mos.commerce` (its own module beside research), `customer_order` (the planned `order`), `order_refund`, `conversion` and `vault_secret` (migration 0107, ADR-023); the signed API `POST /api/v1/ingest/orgs/{o}/brands/{b}/orders` and `/conversions` (key id, timestamp within five minutes, HMAC-SHA256 of method, path and body; each item once by its external id, refunds added to their order, another content under a known id refused); ingestion keys issued, rotated (24 hours of grace) and revoked by owners with a second factor, shown once; customers kept only as an HMAC under the organization's key in the vault; reads `mos.commerce.api` (orders, revenue per currency, conversions) and `GET /orders`, `/conversions`, `/revenue`. Tests: `tests/test_commerce_ingest.py`. CSV import (`mos.commerce.imports`: orders with one row per refund, or conversions; amounts exact, rows refused by line, counted once with the API) and demo orders (`mos.commerce.demo`, demo realm only, the same each time) at `POST /orders/import` and `/orders/demo`; Studio "Sales" (totals per currency, recent orders, the demo badge and a switch to sample sales, the file import, sample orders, and the keys: made, replaced and stopped by an owner, the secret shown once). Tests: `tests/test_commerce_import.py`, `apps/web/test/sales.test.ts`, `e2e/sales.spec.ts`. Not yet: Shopify orders (OD-19, later).** `conversion` and `order` (brand, source, external id, value, refunds, margin where given, a keyed-hash customer ref, `dedup_key` unique): a signed server-to-server API per brand (key in the vault, idempotent by external id) and CSV import; Shopify orders for Shopify brands later (OD-19) | L | 2.6.x | the same conversion sent twice counts once (test) |
| 7.6.2 | **Built (2026-12-17): `order_touchpoint`, `attribution_record`, `attribution_setting` (migration 0109); touchpoints with each order (signed API and CSV), channel from `gclid`/`fbclid` or `utm_source`, our campaign and content ids from `mos-<uuid>` UTM values; `mos.commerce.utm.tag` (deterministic UTM builder, not yet called: no module writes outbound links); first touch, last touch, linear (unavailable below the brand's coverage setting, 60%); platform-reported conversions and revenue per platform (`mos.measurement.platform_reported`), and the engine rule that no KPI reading a platform-reported metric is computed across channels (test over every KPI version); Studio "Where sales came from" on Sales. Tests: `tests/test_attribution.py`.** Touchpoints from our tagged links (UTM parameters naming our campaign and content ids) and the click ids in first-party orders; `attribution_record` per order and model: first touch, last touch, linear (only above the configured coverage) and platform reported (labelled) | L | 7.6.1 | P7 exit 4: no cross-platform conversion sum (registry rule and test) |

### E7.7 Commercial dashboards
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 7.7.1 | **Built (2026-12-17, ads twins and sample orders): `mos.commerce.commercial` computes when read, per brand, realm and window (7, 30 or 90 days), ad spend (confirmed and estimated, `ad_spend@1`), sales after refunds, MER, CAC (cost scope ad spend only, the proposed OD-11 default), ROAS per model (`first_party_roas@1`, overall and per ad channel) and what is left after ad spend (`contribution_after_ad_spend@1`); every MetricValue names its model and window; per currency with no FX. `GET /commercial`, Studio "Money". Tests: `tests/test_commercial.py`, `apps/web/test/commercial.test.ts`, `e2e/money.spec.ts`.** Registry KPIs and a Studio "Commercial" page: confirmed spend, first-party revenue, MER, ROAS (attributed revenue over spend, model and window always in the output), CAC (cost scope per organization, OD-11), contribution where margins are known; each with its model, window, limitations and classification | M | 7.6.2, 7.5.1 | every number names its model and window |

### E7.8 Emergency pause
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 7.8.1 | **Built: safety action types (`ActionType.safety`; `ads.pause` is one) that no pause or suspension refuses, at the gateway or at redemption; a third requester type `pause` that may ask only for safety actions and is decided by the pause itself (no policy rules, no approvals); `pause_switch.pause_platform` (migration 0087; set at activation, at break-glass, or by asking the same scope again with it on); `mos.ads.pausing` and the CampaignPause workflow (relay `governance.pause.activated` and `governance.pause.platform_requested`), one `ads.pause` per pause and campaign (key `ads-pause:<pause>:<campaign>:<n>`), verified by reading the campaign back paused. Tests: `tests/test_campaign_pause.py`, `tests/test_campaign_pause_workflow.py`. Not yet: the Studio checkbox, and pausing a campaign while it is still launching.** A test times activation to the first refused action (under 5 seconds at the gateway and at the worker's check before it executes); the pause's "also pause platform campaigns" option issues `ads.pause` for every active campaign under it (allowed under a pause, idempotent per pause and campaign, verified by read); releasing a pause resumes nothing on its own | M | 7.4.2 | P7 exit 5 |

### E7.9 Exit
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 7.9.1 | **Built (2026-12-17, twins): `apps/api/tests/test_p7_exit.py` passes the five criteria through the relay, Temporal and the connector worker (concurrent launches held to a hard budget with holds committed and released by the worker; one alert for an injected discrepancy; decisions refused without rationale, data refs or expected outcome and their outcomes filled in by AdOutcomes; no cross-platform sum with first-party orders counted once by key; the pause refusing at gateway and worker under 5 s, then `ads.pause` verified by read); recorded in PROJECT_STATUS.md. Live: the owner's ad accounts, Meta app review, a Google developer token.** `tests/test_p7_exit.py` shows the five criteria end to end on the twins (relay, Temporal, connector worker); live criteria follow the owner's ad accounts | M | E7.1–E7.8 | recorded in PROJECT_STATUS.md |

## Phase 8 — Autonomous optimization (task level, 2026-12-17)
Planned 2026-12-17 by the owner's standing instruction to continue straight into later phases, while the rest of P6 and P7 is still being built in parallel. P8 exit criteria are in DEVELOPMENT_ROADMAP.md. The roadmap's lead-time item (60 to 90 days of live data) cannot be met yet: everything below is built and tested on demo data and the twins first (`data_realm='demo'`, badged), and P8 exit is recorded on them, like P5 to P7. Work that needs unfinished P7 parts (first-party conversions 7.6.x, the paid media agent 7.4.4, ad sets and ads 7.4.2 part 2) is marked with that dependency and waits.

**Ground rules for P8.**
- **Statistics are code, never a model** (constraints 3 and 5): sample sizes, tests, intervals, anomaly scores and decision scores are deterministic functions in Python with fixed, versioned methods (`two_proportion@1`, `welch@1`, `robust_z@1`…), each unit-tested against published worked examples. A model may write a hypothesis or explain a result in words; it never produces a number.
- **Not enough data means no decision**: every optimization step first runs its sufficiency gate (AUTONOMY_POLICY.md §5: at least 1,000 impressions and 30 conversions, or clicks for traffic objectives, per arm; past the platform's learning period; no change to the same thing in the last 72 hours unless it is a safety pause). A gate that fails returns `insufficient_data` with what is missing and how much more is needed, and the step proposes nothing (P8 exit 1).
- **Correlation is never called causal**: only a randomized experiment, or a platform lift study, may be labelled `causal`; everything else (before and after, trends, anomalies) is `observational`, and the UI says so in plain words ("we saw this happen together; we have not proven one caused the other").
- **An experiment is designed before it starts and judged once**: its hypothesis, primary KPI, minimum effect worth finding, significance level, power, the sample size that follows and the planned end are stored and locked at start. Peeking does not end it early except by its pre-declared stopping rule. A conclusion is proposed in code and accepted by a person who is not its creator (constraint 12) (P8 exit 2).
- **Decisions are reproducible**: every optimization decision stores its inputs (observation and calculation ids, the objective weight set version and floors, the gate result, method versions) so the same code over the stored rows gives the same score and the same choice (P8 exit 4).
- **Autonomy stays inside delegated boundaries**: an agent's optimization action is an `ActionRequest` like any other; L4 runs only what a routine check in code calls routine, L5 still respects ceilings, hard budgets, the always-human list and `first_spend`; any doubt (missing field, other currency, unknown action) fails safe to approval. Fuzzed inputs never execute outside the boundary (P8 exit 3).
- **Plain words**: the Studio says "test", "winner", "not enough data yet", "unusual change", "people are tiring of this ad"; the statistics' own terms are one tap away.

**Order.** 8.1.1 statistics library, then 8.1.2 experiments and 8.2.1 sufficiency gate (both use it), 8.3.1 anomaly detection, 8.2.2 decision scoring, 8.5.1 learnings, 8.4.1 routine rules and demotion, 8.1.3 experiment analysis, 8.3.2 fatigue, Studio pages, 8.6 workflow builder, exit.

### E8.1 Experiment engine
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 8.1.1 | **Built (PR #258): `mos/measurement/stats.py`, no callers yet.** `mos.measurement.stats`: sample size for two proportions and two means (normal approximation, two-sided), two-proportion z test with Wilson and Newcombe intervals, Welch's t test, a beta-binomial posterior for "chance B beats A", Holm correction for several arms, an O'Brien-Fleming style alpha spending table for pre-declared interim looks; every function exact on `Decimal`/`int` inputs where it can be and checked against worked examples | M | 2.6.x | results match published examples to 4 decimals; invalid inputs raise, never return 0 (tests) |
| 8.1.2 | **Built (PR #282, migration 0114): `mos.experiments`, content tests only; `experiment.start` needs `planning.write` and spends nothing.** `mos.experiments` (new module beside ads): `experiment` and `experiment_arm` (migration; brand, hypothesis, evidence refs, kind `content` (organic posts, A/B of copy or creative) or `paid` (needs 7.4.2 part 2), primary KPI from the registry, minimum detectable effect, alpha, power, required sample per arm from 8.1.1, planned start and end, stopping rule, status draft → running → stopped/concluded, design locked at start); routes under `/brands/{b}/experiments`; `experiment.start` through the gateway (spends only for `paid`, with its reservation); audit on every change | L | 8.1.1, 2.4.1 | a running experiment's design cannot change (409); the gateway decides every start (tests) |
| 8.1.3 | **Built (PR #285, migration 0128): `experiment_analysis`/`experiment_result`, conclusion accepted by someone other than the creator.** Analysis: `experiment_result` per arm from `measurement` (the arm's posts' or campaigns' observations, read through the registry), the effect, interval, p-value or posterior, whether the sample was reached; the proposed conclusion (`winner`, `no_difference`, `inconclusive`, `stopped_early`) in code; accepted or rejected by a reviewer who is not the creator; correlation-only data labelled `observational` | M | 8.1.2 | P8 exit 2: design, sample size and uncertainty are recorded; a creator cannot accept their own conclusion (tests) |
| 8.1.4 | Studio "Tests" page: draft a test (plain-words form: "what do you want to learn", "what counts as better"), required sample and how long it may take, progress, result with its uncertainty in words | M | 8.1.3 | demo badge; "not enough data yet" instead of a result before the sample is reached |

### E8.2 Decision engine
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 8.2.1 | **Built (PR #259, migration 0101): `mos.optimization.gates`, `optimization_threshold`; ad campaigns report no conversions until 7.6.x, so non-traffic gates are unavailable.** `mos.optimization.gates`: the sufficiency gate from AUTONOMY_POLICY.md §5, thresholds per organization within platform bounds (`optimization_threshold`, migration), the learning period from `ad_campaign.learning_until`, the 72-hour cooling-off from earlier decisions on the same entity | S | 8.1.1, 7.4.3 | P8 exit 1: small samples give `insufficient_data` with what is missing (tests, including Hypothesis over sample sizes) |
| 8.2.2 | **Built (PR #281, migration 0113): `mos/optimization/scoring.py` (`decision_score@1`), `optimization_decision`; proposes only.** `mos.optimization.scoring`: candidates (keep, scale, reduce, pause, swap) scored against the brand's current objective weight set (normalized weights, floors that cannot be traded away), each KPI change normalized by its uncertainty; hysteresis (a new choice must beat the current one by a margin and hold for two evaluations); `optimization_decision` (migration: brand, kind, proposal, rationale, data refs, weights version, gate result, method versions, expected outcome, observed outcome, action request id) | L | 8.2.1, 1.6.x | P8 exit 4: replaying a stored decision over its stored inputs gives the same scores and choice (test) |
| 8.2.3 | **Built (PR #322): `mos/optimization/outcomes.py` copies the engine's ad decision outcome; demotion already counted engine misses.** Observed outcomes for optimization decisions, as for ad decisions (7.4.3): after the window, measured with its classification; two verified negative outcomes in a row for the same action type feed demotion (8.4.2) | S | 8.2.2 | missing gives `unavailable`, never a negative outcome (test) |

### E8.3 Anomaly and fatigue detection
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 8.3.1 | **Built (PR #238, migration 0122): `mos.measurement.anomalies` (`robust_z@1`), `metric_anomaly`.** `mos.measurement.anomalies`: daily series per brand, channel and KPI checked with a robust z-score (median and MAD over the trailing 28 days, by weekday where 8 or more weeks exist); `metric_anomaly` (migration; KPI, day, value, expected range, score, direction, method version, status new → acknowledged/dismissed); run after each sync; one alert per series and day; thin history is `unavailable` with the reason | M | 2.6.x | an injected spike is found; a series with missing days never treats them as zero (tests) |
| 8.3.2 | **Built for posts (PR #312, migration 0123): `creative_fatigue`; ad campaigns unavailable until reach is synced.** Creative fatigue: for a post or ad with daily reach and frequency, falling CTR or engagement rate while frequency rises, judged by a trend test over at least 7 days; a "people are tiring of this" note with the numbers | S | 8.3.1, 7.2.1 | detected on a twin campaign built to tire; not on a stable one (tests) |
| 8.3.3 | Studio: unusual changes on the brand's home and an "Alerts" list, each with the expected range in words and acknowledge or dismiss | S | 8.3.1 | demo badge |

### E8.4 Autonomous execution
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 8.4.1 | **Built (PR #318): `mos/ads/routine.py`; requester `optimization.engine@1` asks from a gate-passing optimization decision (`POST /brands/{b}/optimization-decisions/{id}/request`); Hypothesis tests for P8 exit 3.** Routine rules in code for the optimization actions the policy names routine at L4 (`ads.budget_change` within ±20% per campaign per 24 h and ±10% of a channel's monthly budget per week; `ads.pause` on a gate-passing negative decision), passed to `governance.service.submit(routine=...)`; property tests with fuzzed payloads (Hypothesis) over every action type and level | M | 8.2.2, 7.4.3 | P8 exit 3: no fuzzed input executes outside the delegated boundary (test) |
| 8.4.2 | **Built (PR #241, migration 0096): see PROJECT_STATUS.md.** Automatic one-level demotion (AUTONOMY_POLICY.md §7) on a policy incident, a spend discrepancy above the threshold (7.5.1), two verified negative outcomes in a row of the same autonomous action type, or an integration anomaly (expired sign-ins, repeated errors); recorded as an autonomy change by `system` with the reason, owners notified; promotion stays a suggestion (§6) | M | 2.4.3, 7.5.1 | demotion happens once per incident and never raises a level (tests) |
| 8.4.3 | **Built (PR #261): `mos.promotion`, `GET /orgs/{o}/governance/autonomy/promotion-suggestions`.** Promotion suggestions (§6): the 30-day figures (override rate, QA first pass, incidents, publishing success) per department and channel in code, shown to owners; never applied automatically | S | 2.4.3 | the suggestion names its figures (test) |

### E8.5 Learning records
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 8.5.1 | `learning_record` (migration): a finding from a concluded experiment or a decision outcome, with its evidence, classification (`causal` only from an accepted experiment) and scope; promoted to the brand's knowledge (`confirmed` facts) only after a person accepts it; agents read promoted learnings through `agent_context` | M | 8.1.3, 1.5.x | an unaccepted or observational finding is never promoted as causal (tests) |

### E8.6 Workflow builder
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 8.6.1 | Workflow definitions as versioned data (steps from a code catalogue of activities, approvals, waits), validated in code (no cycles, every side effect through the gateway, creator ≠ reviewer kept); a Studio editor (after the new navigation lands) | L | 2.2.x | an invalid definition is refused with the step at fault (tests) |

### E8.7 Exit
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 8.7.1 | **Built (PR #324): `tests/test_p8_exit.py`, the four criteria on demo data and twins.** `tests/test_p8_exit.py` shows the four criteria on demo data and the twins; live criteria follow 60 to 90 days of the owner's live data | M | E8.1–E8.5 | recorded in PROJECT_STATUS.md |

## Phase 9 — Enterprise and scale (task level, 2026-12-17)
Planned 2026-12-17 with P8. P9 exit criteria are in DEVELOPMENT_ROADMAP.md. Two of them need things only the owner can arrange: an independent penetration test (a vendor) and a load test and restore drill on real infrastructure (staging on AWS, OD-06 login provider). Everything that can be built and proven in code and CI is built first; the rest is prepared as scripts and runbooks.

**Ground rules for P9.**
- **Usage comes from ledgers, never counters kept on the side**: billing usage for a period is a query over the ledgers that already exist (model and media costs, publish attempts, synced observations, seats, gateway decisions), versioned as `usage_meter@n`, so the same period always gives the same figures (P9 exit 3). Money is integer minor units with a currency.
- **No payment provider until the owner picks one**: plans, limits and invoices are built as data and checked in code; charging cards waits on a decision (OD-20, proposed: Stripe Billing, or Razorpay for India-first).
- **Enterprise sign-in follows the login provider** (OD-06): SAML/OIDC single sign-on and SCIM provisioning are taken from the provider when it offers them; custom roles are only ever a subset of the built-in permissions.
- **Isolation is tested from outside too**: the isolation suite grows a black-box mode that drives the public API with two organizations' tokens, as a pen tester would, before the vendor's test.

**Order.** 9.2.1 usage meters, 9.5.1 load test harness, 9.5.2 backup and restore drill, 9.6.1 black-box isolation suite, 9.1.2 custom roles, 9.2.2 plans and limits, 9.3.1 report builder, 9.4.1 localization (after the new navigation lands), 9.1.1 SSO/SCIM (after OD-06), 9.7.1 connector SDK, exit.

### E9.1 Enterprise sign-in and roles
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 9.1.1 | Single sign-on per organization (SAML or OIDC through the login provider), verified email domains, SCIM user provisioning and deprovisioning (a removed user's sessions end) | L | OD-06 | a deprovisioned user is refused at once (test) |
| 9.1.2 | Custom roles: an organization's named role is a subset of built-in permissions (never more than the creating owner holds; owner-only permissions excluded), versioned, audited; the permission matrix tests run over custom roles too | M | 1.2.x | a custom role can never grant what its creator lacks (tests) |

### E9.2 Billing and usage
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 9.2.1 | **Built (PR #237, migration 0125): `mos.billing`, `usage_statement`.** `mos.billing.usage`: `usage_meter@1` over existing ledgers per organization and calendar month (UTC): AI cost (model and media calls, minor units per currency), published posts, emails and WhatsApp messages sent, synced observations, active seats, gateway decisions; `GET /orgs/{o}/usage?month=`; a snapshot table `usage_statement` (migration) that stores the figures with the ledger row counts and a hash of the inputs | M | 2.7.x | P9 exit 3: recomputing a closed month from the ledgers gives the stored statement (test) |
| 9.2.2 | Plans and limits as data (`plan`, `organization_plan`, migration): seats, brands, monthly AI spend and posts; limits enforced in code before work starts (quota check, like 2.7 quotas); a Studio "Plan and usage" page | M | 9.2.1 | over a limit refuses with what was used and the limit (tests) |
| 9.2.3 | Charging and invoices through the chosen provider | M | OD-20 | invoices match statements (test) |

### E9.3 Report builder
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 9.3.1 | Saved reports: chosen registry KPIs, dimensions and periods as data, run through `measurement` (every value a `MetricValue`), scheduled delivery by email later; export CSV | M | 2.6.x | a report never shows a number without its classification (test) |

### E9.4 Localization
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 9.4.1 | UI strings in message catalogues (English first, Hindi next), number, currency and date formatting by the organization's locale (Indian grouping for INR) | M | new navigation | no hard-coded strings in new pages (lint) |

### E9.5 Scale and disaster recovery
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 9.5.1 | **Built in part (PR #245): `tools/load` with seeding, read routes and a CI profile; publishing and syncs in the mix and the staging run not yet.** Load test harness (`tools/load`): seeds N organizations of demo data and drives reads, syncs and publishing at the target mix (500 orgs, 50k posts a month, 10M observations a month); reports p95 per route against the 400 ms target; a small profile runs in CI | M | 1.x | the CI profile passes; the full profile is a documented run on staging |
| 9.5.2 | Backup and restore drill: scripted point-in-time restore of Postgres and object storage into a scratch environment, checks row counts and the audit chain, times RPO and RTO (15 min / 4 h); runbook in DEPLOYMENT_ARCHITECTURE.md | M | staging | P9 exit 4 on staging (needs AWS) |
| 9.5.3 | `metric_observation` partitions by month (deferred since PR #17), expand/contract | M | 2.6.x | the migration is reversible; queries keep their plans (tests) |

### E9.6 Hardening and penetration test
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 9.6.1 | **Built (PR #243): `tests/test_blackbox_isolation.py`; it found and fixed a brand-scope gap in `mos/api/deps.py`.** Black-box isolation suite: every public route called with another organization's ids under a valid token of the first (generated from the OpenAPI document, so a new route is covered automatically) | M | 1.2.x | zero cross-tenant reads or writes (test) |
| 9.6.2 | Security headers, rate limits per token, dependency and image scanning pinned (Trivy deferred after CVE-2026-33634); a vendor's penetration test of staging | M | staging, vendor | P9 exit 2 |

### E9.7 Integration SDK
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 9.7.1 | Connector SDK documentation and a template package so a new platform is added with its twin and the conformance kit; marketplace listing later | M | 2.5.x | the template passes the kit (test) |

### E9.8 Exit
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| 9.8.1 | P9 exit recorded: 9.2.1 in CI; load, pen test and restore drill on staging | S | E9.1–E9.7 | recorded in PROJECT_STATUS.md |

## Cross-phase — a simple app in plain words, with a chat (task level, 2026-12-17)

Asked by the owner on 2026-12-17:
- "ensure that the interface is simple and also has a chat-based interface available within it";
- the chat can take a person to any part of the tool, change settings, pass instructions to agents and tools, explain and get reports, and set scheduled tasks;
- no jargon: the app is "for business owners as much as it is for CMOs", and even Google and Meta terms are said simply;
- a much better UI built on a good free open-source UI pack, modern, with refined movement, and progressive disclosure so nothing overwhelms while every detail can still be managed.

The ground rules stay the same:
- the chat never acts on its own: it proposes, and the person taps Confirm, which runs the request as that person with their permissions at that moment;
- autonomy, budgets, pauses and policy rules keep their second sign-in step, so the chat only links to their pages;
- every number in a reply is one a tool read from measured data, or the reply is held back;
- the assistant is an agent definition with read-only tools, active only with an evaluation of at least 80%.

### EX.1 UI kit
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| X.1.1 | **Built (2026-12-17, PR #236): `packages/ui` on shadcn/ui patterns (MIT) and Radix Primitives, motion, Lucide icons; refreshed tokens; Tooltip, Term, Disclosure, Sheet, Tabs, Skeleton, Kbd, FadeIn; rules for progressive disclosure and motion in UI_UX_DESIGN_SYSTEM.md.** | M | — | every story renders in light and dark with no axe violations |

### EX.2 App shell and navigation
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| X.2.1 | **Built (2026-12-17, PR #257): Home and Approvals plus seven menu groups, plain-word labels with the earlier names as search aliases, a top bar (search, pause status, approvals count, account menu), the menu's state in a cookie.** | M | X.1.1 | every page opens from the menu and search finds it by its earlier name |

### EX.3 Plain words
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| X.3.1 | **Built (PR #257): `lib/glossary.ts`, plain words for platform and marketing terms with the platform's own term on hover, focus or tap.** | S | X.1.1 | each KPI registry key has plain words |
| X.3.2 | Page-by-page sweep: plan pages, reach and results pages, AI controls and settings pages say things plainly; busy pages put details behind "Show details" | L | X.2.1 | browser tests read the plain labels |

### EX.4 In-app chat assistant
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| X.4.1 | **Built (2026-12-17, PR #251): `mos.assistant` conversations and messages (migration 0098), `d0.assistant` (read-only tools, evaluated 1.0), checked answers, destinations and proposals from code catalogues; a reply with a number no tool showed is held.** | L | — | another member never sees a person's conversation |
| X.4.2 | Confirm a proposed request: run it as the person, once, within 30 minutes, with their permissions checked then (PR #256) | M | X.4.1 | an expired or used proposal is refused |
| X.4.3 | The chat panel on every page and an Ask page (PR #265) | M | X.4.2, X.2.1 | browser test: answer, link, confirm, held, step-up link, failure |
| X.4.4 | Scheduled tasks from the chat: set up, pause, resume and remove them as proposals (`d0.assistant` v2, needs its evaluation) | M | X.4.2, X.5.1 | a schedule is made only on Confirm |

### EX.5 Scheduled tasks and saved reports
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| X.5.1 | **Built (2026-12-17, PR #254, migration 0102):** `mos.scheduled_tasks`: a results summary, a check for rising searches or a research question, daily, weekly or monthly at a time in a time zone, run as the person who set it up; saved results reports keep each KPI's `MetricValue` | L | — | a run happens once per due time; a person who lost access pauses the task |
| X.5.2 | Scheduled tasks and Saved reports pages (PR #267) | M | X.5.1, X.2.1 | browser test: set up, run now, open the report, pause, resume, remove |

## Growth additions — eight features (task level, 2026-12-17)

Asked by the owner on 2026-12-17 ("Incorp all 8"), from this list:
1. **Competitor watch**: competitors' ads, prices, new pages and posts, with alerts on changes.
2. **Reviews and reputation**: Google and app-store reviews in, reply drafts, complaints flagged.
3. **Landing page tester**: page variants and split tests run for the person.
4. **Influencer finder**: relevant creators, outreach drafts, results tracked.
5. **Lead scoring and CRM sync**: leads ranked by how likely they are to buy, synced with HubSpot or Zoho.
6. **Festival and season planner**: campaigns planned ahead of Indian festivals and travel seasons.
7. **Mobile app with alerts**: approve posts and spending and get daily summaries on the phone.
8. **Voice of customer**: what customers say across comments, reviews and WhatsApp, summed up.

Built in this order, each on simulated twins first (`data_realm='demo'`, badged) until the owner supplies the credentials listed at the end. The ground rules stay the same:
- every reply, sync, push and site change is an `ActionRequest` through the Action Gateway (constraint 2);
- scores, ranks, change detection, theme counts and festival dates are computed in code; a model only drafts words, and an agent is active only with an evaluation of at least 80%;
- nothing scrapes or browser-automates against a platform's terms (constraint 14): public pages are read only where `robots.txt` allows, at a low rate, through the existing research page reader;
- nothing is sent to a creator, a reviewer or a lead by software unless the platform's API is meant for it; outreach is drafted for a person to send.

Other threads own P6 trends, SES and community (E6.8–E6.10), P7, P8, P9 and the chat assistant. These features reuse their parts and do not rebuild them: the community inbox (E5.6, E6.8) for comments, the experiment engine (E8.1) for split tests, contacts and consent (E6.5) for leads, the calendar proposals (E3.5) for festival plans, `measurement` for every number.

**Read 2026-12-17 (official pages unless noted).**
- **Meta [Ad Library API](https://developers.facebook.com/docs/graph-api/reference/ads_archive/)** (`ads_archive`, `ad_reached_countries` required): ads that reached no EU country are returned only when they are about social issues, elections or politics. So an Indian competitor's ordinary ads are not in the API unless they also ran in the EU; for those, a person opens the public Ad Library page and pastes the link, and the product keeps it. Google's Ads Transparency Center has no public API, so the same applies there.
- **Instagram [Business Discovery](https://developers.facebook.com/docs/instagram-platform/instagram-api-with-facebook-login/business-discovery)**: with the brand's own professional account token, another professional account's `followers_count`, `media_count` and its media's `like_count`, `comments_count` and `view_count`; age-gated accounts return nothing, and the media cannot be read directly. Used for competitors' posts and for creators.
- **Instagram [Creator Marketplace API](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-facebook-login/creator-marketplace)**: search creators by follower range, audience, interests, engagement and keywords, with `instagram_creator_marketplace_discovery` (advanced access after app review; standard access gives test data only), brand onboarding and the marketplace terms accepted by the brand; 5,000 requests an hour per Instagram account.
- **Google Business Profile** [reviews](https://developers.google.com/my-business/content/review-data): list a location's reviews and `PUT …/reviews/{id}/reply`; a newer Reviews API is in alpha. [Access](https://developers.google.com/my-business/content/prereqs) needs an application with a profile verified and active for 60 days and a website; an approved project has 300 queries a minute (0 means not approved).
- **Google Play** [reply to reviews](https://developers.google.com/android-publisher/reply-to-reviews): only production reviews with text, created or changed in the last 7 days (older ones by CSV export from Play Console); a reply is at most 350 characters of plain text; 200 reads an hour and 2,000 replies a day per app.
- **App Store Connect** [customer review responses](https://developer.apple.com/documentation/appstoreconnectapi/customer-review-responses): list an app's reviews, create or replace one response per review, delete it; an API key from the brand's App Store Connect account.
- **Google Search Central** [A/B testing](https://developers.google.com/search/docs/crawling-indexing/website-testing): no cloaking (Googlebot sees what people see), `rel="canonical"` from each variant URL to the original, 302 (not 301) redirects, and stop the test as soon as there is enough data, then remove the variants.
- **HubSpot** [usage guidelines](https://developers.hubspot.com/docs/developer-tooling/platform/usage-guidelines): private apps 100 requests per 10 seconds (Free and Starter) or 190 (Professional, Enterprise), 250,000 to 1,000,000 a day by tier; Marketplace OAuth apps 110 per 10 seconds per installing account; search has its own limits.
- **Zoho CRM** [API limits](https://www.zoho.com/crm/developer/docs/api/api-limits.html): credits per 24 hours by edition (Free 5,000; Standard 5,000 + 250 a user; Professional 10,000 + 500 a user; Enterprise 15,000 + 1,000 a user), 1 credit per 10 records on insert, update and upsert, at most 100 records a call, 5 to 25 calls at once by edition.
- **ASCI** [influencer guidelines](https://www.ascionline.in/wp-content/uploads/2023/08/GUIDELINES-FOR-INFLUENCER-ADVERTISING-IN-DIGITAL-MEDIA.pdf): a paid or gifted post carries an upfront label (Advertisement, Ad, Sponsored, Collaboration, Partnership, Employee, Free gift, Affiliate) plus the platform's paid-partnership tool; not buried in hashtags or behind "more"; on video, on screen for set lengths.
- **Indian holidays**: the Government of India's gazetted holidays for 2027 (DoPT O.M. F. No. 12/2/2023-JCA, 16 July 2026, read through a copy of the order): Republic Day 26 Jan, Id-ul-Fitr 10 Mar, Holi 23 Mar, Good Friday 26 Mar, Ram Navami 15 Apr, Mahavir Jayanti 19 Apr, Bakrid 17 May, Buddha Purnima 20 May, Muharram 16 Jun, Independence Day and Milad-un-Nabi 15 Aug, Janmashtami 25 Aug, Gandhi Jayanti 2 Oct, Dussehra 9 Oct, Diwali 29 Oct, Guru Nanak's Birthday 14 Nov, Christmas 25 Dec. Moon-sighted dates can move by a day; regional festivals (Onam, Pongal, Durga Puja) differ by state. So the list is starter data that a person can change, never code.
- **Web Push on iPhone** ([WebKit](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/)): iOS and iPadOS 16.4 or later, only for a web app added to the Home Screen with a manifest whose `display` is `standalone` or `fullscreen`; permission asked only after a tap; the standard Push API, Notifications API and service workers; push endpoints on `*.push.apple.com`. Android Chrome and desktop browsers use the same standard (VAPID keys). So the mobile app starts as an installable web app with push, with no app-store review; a native app is reconsidered only if the owner needs something a web app cannot do.

### EG.1 Competitor watch
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| G.1.1 | `competitor_watch` per brand: a competitor (from the brand's competitor list, 1.4.4) and what to watch: public page URLs (prices, new pages), its Instagram username, Ad Library links a person pastes. URLs are checked against `robots.txt` before they are saved | M | 1.4.4 | a URL that `robots.txt` disallows cannot be added |
| G.1.2 | Snapshots: each watch is read on a schedule (at most daily) by the research page reader or the Business Discovery reader (twins first); each `competitor_snapshot` keeps a content hash, the prices found in code (currency + integer minor units), the page's links and the account's counts | M | G.1.1 | the same content read twice is kept once |
| G.1.3 | Changes in code: a new page, a price up or down (by how much), a new ad link, followers or posts moving more than usual; each `competitor_change` names the two snapshots it compares | M | G.1.2 | a price change names its before and after |
| G.1.4 | Alerts: a change marked important becomes a notification (G.7) and can become a research finding a person keeps | S | G.1.3, G.7.2 | a dismissed change never alerts again |
| G.1.5 | Page "Competitors" (Plan): each competitor's watches, latest numbers and changes | M | G.1.3 | browser test |

### EG.2 Reviews and reputation
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| G.2.1 | Review readers (twins first): Google Business Profile locations, Google Play apps (last 7 days only), App Store apps; `review` kept once per platform id, with rating, text, author's public name, time and the brand's reply | M | 2.5.x | the same review read twice is kept once |
| G.2.2 | Flags in code: complaint (1–2 stars, or a complaint word list the brand edits), needs a reply, urgent (legal, safety, refund words); an agent's category suggestion (draft until evaluated) never overrides a rule | S | G.2.1 | a 1-star review is a complaint whatever an agent says |
| G.2.3 | Reply drafts (`d9.review_responder`, draft until evaluated): polite, approved claims only, within the platform's length (Play 350); QA runs the existing checks | M | G.2.2, 4.4.x | a draft over the limit fails QA |
| G.2.4 | Replying: action `reviews.reply` (public-facing) through the gateway; below L4 a person approves every reply; at L4 a reply to a 4–5 star review with no flag is routine; a complaint always needs a person | M | G.2.3 | a reply to a complaint is never routine |
| G.2.5 | Rating numbers into `measurement` (average rating, reviews, complaint share per platform and week; no reviews is `unavailable`, not zero) and page "Reviews" (Reach customers) | M | G.2.1 | browser test: draft, approve, reply on a twin |

### EG.3 Landing page tester
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| G.3.1 | A landing page test: an original live page of the brand's site, one to three variants (edited copies drafted as site changes, through QA), the conversion KPI and the stopping rule from the experiment engine (sample size, longest run) | M | 8.1.x, 6.1.x | a test with no conversion KPI is refused |
| G.3.2 | Running it: each variant is published as a new page with `rel="canonical"` to the original; the split is the CMS's (or a 302 split by the ad's final URL); never cloaked; `website.publish_new_page` through the gateway | M | G.3.1 | a variant without the canonical link fails its check |
| G.3.3 | Results per variant from `measurement` (sessions and conversions by page from GA4); the conclusion comes from the experiment engine, accepted by a reviewer who did not create the test | M | G.3.2, 8.1.3 | too few sessions gives `inconclusive` |
| G.3.4 | Ending it: the winning copy becomes a site change of the original, the variants are unpublished; both through the gateway | S | G.3.3 | variants are removed when a test ends |
| G.3.5 | Page "Page tests" (Reach customers) | M | G.3.1 | browser test |

### EG.4 Influencer finder
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| G.4.1 | `creator` per brand: platform, public handle, why found (Creator Marketplace search, a person added it, it tagged the brand), counts from Business Discovery or the YouTube Data API; fit scored in code (topic overlap with the brand's keywords, engagement rate, audience country where reported) | M | 2.6.5 | a creator with no counts has no engagement rate (unavailable) |
| G.4.2 | Outreach drafts for a person to send from their own account; no automated messages (Instagram messages only answer people who wrote first); the brief says the post needs an ASCI label | S | G.4.1 | a draft never sends itself |
| G.4.3 | Deals and results: a deal (fee in minor units, dates, the link with UTM tags and an optional discount code); results from `measurement` (visits and orders by UTM or code); the post's label checked against the ASCI list | M | G.4.2, 7.6.x | a post without a label is flagged |
| G.4.4 | Page "Creators" (Reach customers) | M | G.4.1 | browser test |

### EG.5 Lead scoring and CRM sync
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| G.5.1 | Lead score in code (`lead-score@1`): points from the contact's consented activity (email opens and clicks, WhatsApp replies, site sign-ups, orders) with decay by age; each score lists the facts it used; a contact with no activity has no score | M | 6.5.x | a score names the events behind it |
| G.5.2 | CRM connectors (twins first): HubSpot contacts batch upsert (by email) and Zoho CRM Leads upsert (100 a call), within their limits; field mapping per brand; only contacts whose consent allows it | M | G.5.1, 2.5.x | a contact without consent is never sent |
| G.5.3 | Syncing: action `crm.sync` through the gateway with an idempotency key per batch; outcome per contact; at L3 and up routine, below that a person approves each run | M | G.5.2 | the same batch twice is sent once |
| G.5.4 | Page "Leads" (Reach customers): ranked leads, why, and sync runs | M | G.5.1 | browser test |

### EG.6 Festival and season planner
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| G.6.1 | `season_event` per organization: name, dates, kind (festival, holiday, travel season, sale), regions, and how many days ahead to plan; starter list from the 2027 gazetted holidays and common Indian travel seasons, all editable | S | — | a person can change or remove every starter date |
| G.6.2 | Plan ahead in code: for each event in the next 120 days, the date to start planning, to brief and to publish; events that overlap a draft or planned calendar are shown, and a person makes a calendar proposal (E3.5) from one | M | G.6.1, 3.5.x | a proposal names its event and dates |
| G.6.3 | Page "Festivals & seasons" (Plan) | S | G.6.2 | browser test |

### EG.7 Mobile app with alerts
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| G.7.1 | Installable web app (supported on iPhone and iPad from iOS 17, the owner's minimum; Android and desktop browsers as they are): manifest (`display: standalone`, icons), a service worker that caches no brand data, and layouts that fit a phone for Home, Approvals and the alerts page | M | X.2.1 | Lighthouse "installable" passes |
| G.7.2 | Alerts: `notification` per person (approvals waiting, a budget reaching its limit, a competitor change, a complaint review, the daily summary), read and unread; every one links to its page | M | — | a person sees only their own |
| G.7.3 | Push: `push_subscription` per person and device (Web Push, VAPID keys sealed in the vault); sending is action `notify.push` through the gateway to the person's own devices; a gone endpoint (404, 410) is removed | M | G.7.2 | a push to another person's device is impossible |
| G.7.4 | Daily summary at a time the person picks (scheduled tasks, X.5.1), with numbers from `measurement` only | S | G.7.2, X.5.1 | missing numbers say "not available" |
| G.7.5 | Approving on the phone: the existing approvals flow with its second sign-in step; nothing skips it | S | G.7.1 | browser test on a phone viewport |

### EG.8 Voice of customer
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| G.8.1 | Themes in code (`voc@1`): what customers wrote (comments, reviews, WhatsApp messages, chat assistant excluded) in a period, matched to themes the brand edits (each a few words) and to the review flags; counts, share and change against the period before per theme and source; each count links to its messages | M | G.2.1, 5.6.x | a period with no messages is unavailable, not zero |
| G.8.2 | A summary in words (`d10.voice_of_customer`, draft until evaluated) from the counted themes and quoted messages; a sentence with a number the counts do not hold is held back | M | G.8.1 | a held summary says why |
| G.8.3 | Page "What customers say" (Results & money) | M | G.8.1 | browser test |

**What the owner supplies before anything goes live** (each feature works on twins until then):
| Feature | Needed |
|---|---|
| Competitor watch | Nothing for public pages; the brand's Instagram account connected (already in 2.5) for Business Discovery |
| Reviews | Google Business Profile API access (application; the profile verified for 60 days); a Google Play service account with the Play Console's "Reply to reviews" permission; an App Store Connect API key |
| Landing page tester | A connected CMS (6.2) and GA4 (2.6.5) |
| Influencer finder | Meta app review for `instagram_creator_marketplace_discovery`, brand onboarding to the Creator Marketplace; a YouTube Data API key |
| Lead scoring and CRM | A HubSpot private app token or Zoho CRM OAuth client, and the field mapping |
| Festival planner | Nothing; a person checks the starter dates |
| Mobile alerts | Nothing for Android and desktop; iPhone users add the app to the Home Screen (iOS 17 or later: the owner chose 17 as the minimum on 2026-12-17, though Web Push works from 16.4) |
| Voice of customer | Nothing more than the sources above |

## Growth additions, part 2 — eight more features (task level, 2026-12-17)

Asked by the owner on 2026-12-17 ("add all 8"), from this list:
1. **Referral and loyalty programmes**: invite codes and rewards, tracked to sales.
2. **Abandoned booking recovery**: follow-up messages on WhatsApp and email when someone drops off.
3. **AI video ads**: short reels made from the brand's best posts.
4. **Customer groups**: customers sorted by how recently and how often they buy, with targeting to match.
5. **Budget planner**: "what if I move ₹1 lakh to Google?" forecasts.
6. **Brand safety monitor**: alerts when the brand appears next to bad content or on fake accounts.
7. **Multi-language content**: Hindi and regional-language versions of posts and pages.
8. **Weekly AI marketing review**: a plain-language summary with the top three actions to take.

Kept apart from part 1 (competitor watch, reviews, page tests, creators, leads, festivals, mobile alerts, voice of customer; "Growth additions" above). Built in the order below: customer groups first, because referrals, recovery and the review use them. The ground rules stay the same:
- every message, ad change, block list and publish is an `ActionRequest` through the Action Gateway (constraint 2); messages go only to contacts whose consent allows that channel and purpose (E6.5);
- groups, scores, rewards, forecasts, safety matches and the review's numbers are computed in code; a model only writes words (translations, the review's plain summary, video scripts), and an agent is active only with an evaluation of at least 80%;
- money is integer minor units with a currency (constraint 11); a forecast is labelled `forecast` and keeps its inputs (constraint 7); no data is `unavailable`, never zero (constraint 6);
- simulated twins first (`data_realm='demo'`, badged) until the owner supplies the accounts listed at the end.

Reuse, not rebuild: orders, customer references and the signed order API (E7.6) for groups, referrals and recovery; contacts, consent and suppressions (E6.5) for every message; WhatsApp templates and broadcasts (E6.6) and email campaigns (E6.5) for sending; the budget ledger and spend records (E7.1) for the planner; the `WeeklyReview` workflow and scheduled tasks (X.5.1) for the review; brand mentions (6.10.5) and the community inbox (E5.6) for fake accounts; channel adaptations, QA and the `MediaProvider` interface (E4) for translations and video. UI localization (9.4.1, Phase 9 thread) translates the app's own screens; EH.6 here translates the brand's content and they share only the list of language codes.

**Read 2026-12-17 (official pages).**
- **WhatsApp [template categories](https://developers.facebook.com/docs/whatsapp/updates-to-pricing/new-template-guidelines/)**: a cart or booking reminder is **marketing** (retargeting), even when the person asked for it; utility templates must follow a person's own transaction and may not promote or offer anything. So a recovery message is a marketing template and needs marketing consent on WhatsApp; a discount in it is fine only there.
- **Meta [estimated daily results](https://developers.facebook.com/documentation/ads-commerce/marketing-api/audiences/reference/estimated-daily-results)** (`/{ad_account}/delivery_estimate`, `/{ad_set}/delivery_estimate`): an outcomes curve of estimated reach and results per spend; rolling out in phases; differs between accounts. **Google Ads [GenerateKeywordForecastMetrics](https://developers.google.com/google-ads/api/docs/keyword-planning/generate-forecast-metrics)**: campaign-level forecast of clicks, `cost_micros`, `average_cpc_micros` (Manual CPC or Maximize Clicks) and conversions (Maximize Conversions) for a future period of at most a year. Both are platform estimates, so the planner shows them as `forecast` with their source, next to its own curve from the brand's history.
- **Meta brand safety**: [Publisher Delivery Reports](https://developers.facebook.com/documentation/ads-commerce/marketing-api/brand-safety-and-suitability/publisher-delivery-report) (`GET /{ad_set}/publisher_delivery_report`, approximate impressions per publisher on in-stream, Reels overlay, Instagram profile feed and Audience Network; last 29 days by default; `brand_safety_third_party_partners` grant and an admin token); [Publisher Block Lists](https://developers.facebook.com/documentation/ads-commerce/marketing-api/brand-safety-and-suitability/block-list) (draft upload then publish, up to 10,000 URLs a list, applied to ad accounts; `block_list_management_v2_api_access` grant, Full Access tier); [Content Block Lists](https://developers.facebook.com/documentation/ads-commerce/marketing-api/brand-safety-and-suitability/content-block-lists) (Facebook, Instagram and Threads post ids, 2M a list, 75 lists per ad account; `brand_safety_content_block_list` grant). Google Ads placement exclusions are negative placement criteria. There is no API to report an impersonating account: a person reports it on the platform, and the product links the form.
- **Meta [Reels ads](https://developers.facebook.com/documentation/ads-commerce/marketing-api/creative/reels-ads)**: full-screen 9:16, under 90 seconds, keep the bottom 35% free of text and logos, no copyrighted music. The video provider is still OD-16 (recommended Luma Ray2 on Bedrock); EH.8 is built behind `MediaProvider` with the deterministic fake and adds the video side of that interface.

### EH.1 Customer groups (recency, frequency, value)
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| H.1.1 | `mos.customer_groups`: recency, frequency and value scores (1–5, `rfm@1`) per customer reference from the brand's orders net of refunds over a window, in code; named groups (Champions, Loyal, New, At risk, Can't lose, Hibernating, Others) from score rules kept as versioned data; a brand with no orders has no groups (`unavailable`) | M | 7.6.1 | the same orders give the same groups; refunds lower value |
| H.1.2 | Snapshots: `customer_group_snapshot` per brand, window and rule version with counts and value per group, and each customer's group; recomputed on request or by a scheduled task; contacts linked by the same customer reference | M | H.1.1 | a snapshot names its rule version and window |
| H.1.3 | Targeting: a group becomes an audience segment (`audience_segment.definition` `{kind: customer_group}`) that email campaigns and WhatsApp broadcasts can pick; only contacts whose consent allows the channel are sent to | S | H.1.2, 6.5.x, 6.6.2 | a group member without consent is left out and counted |
| H.1.4 | Page "Customer groups" (Results): groups, how many, value, and "use for a message" | M | H.1.2 | browser test |

### EH.2 Referral and loyalty programmes
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| H.2.1 | `referral_programme` per brand: reward for the inviter and the friend (fixed amount in minor units or percent, a cap), the order rule (minimum value, first order only), dates, status; `referral_code` per customer reference, unique per brand, made in code | M | 7.6.1 | a code is unique and unguessable |
| H.2.2 | Tracking: an order sent with a referral code (signed order API field) is matched to the code; a self-referral (same customer) or a second first order is refused with a reason; rewards earned are computed in code and kept; refunded orders reverse the reward | M | H.2.1 | a refund within the window cancels the reward |
| H.2.3 | Loyalty points: earn rule (points per currency unit), tiers by points, expiry; `loyalty_ledger` append-only with balance per customer; rewards are recorded, never paid by software (the brand pays them in its own system) | M | H.2.1 | the balance is the sum of the ledger |
| H.2.4 | Results into `measurement`: referred orders, revenue, reward cost, cost per referred order; page "Referrals and loyalty" (Results) | M | H.2.2 | browser test |

### EH.3 Abandoned booking recovery
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| H.3.1 | Started checkouts in: `checkout_started` through the signed order API (dedup key, customer reference, value, items, a link back); an order from the same customer reference after it closes it as recovered | M | 7.6.1 | the same event twice is kept once |
| H.3.2 | Recovery rule per brand: wait (e.g. 1 hour), up to three steps on WhatsApp (marketing template) or email, quiet hours in the brand's time zone, stop on order, opt-out or reply | M | H.3.1, 6.5.x, 6.6.x | no message in quiet hours |
| H.3.3 | Sending: each step is an `ActionRequest` (`recovery.send`) with the idempotency key `recovery:<checkout>:<step>`; only contacts whose consent allows marketing on that channel; at L3 and up routine, below that a person approves the rule once | M | H.3.2 | a contact without consent is never messaged |
| H.3.4 | Results: recovered bookings and value by step and channel into `measurement`; page "Booking recovery" (Reach customers) | M | H.3.3 | browser test |

### EH.4 Budget planner
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| H.4.1 | Response curves in code from the brand's own spend records and outcomes per channel (diminishing returns fit, `curve@1`), with the days used and a fit quality; too little history is `unavailable` with the reason | M | 7.1.3, 7.6.x | fewer than 14 days with spend gives unavailable |
| H.4.2 | Scenarios: "move X from A to B" or a new split of a total; forecast outcomes per channel with a low and high range, labelled `forecast`, kept with inputs; never changes a budget | M | H.4.1 | a scenario names the curves it used |
| H.4.3 | Platform estimates next to ours (twins first): Meta delivery estimate curve, Google keyword forecast; shown with their source | S | H.4.2, 7.2.1 | a platform estimate is labelled with its source |
| H.4.4 | "Apply this plan" makes budget change proposals through the existing budget routes (loosening needs the owner and step-up) | S | H.4.2, 7.1.1 | applying never skips step-up |
| H.4.5 | Page "Budget planner" (Results) | M | H.4.2 | browser test |

### EH.5 Weekly AI marketing review
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| H.5.1 | Review facts in code: last week against the week before for the objectives' KPIs, spend, orders, best and worst posts, open approvals; each fact a `MetricValue` | M | X.5.1 | a missing KPI is unavailable, not zero |
| H.5.2 | Top three actions in code: candidates from existing proposals (budget, page refresh, opportunities, recovery, approvals waiting), ranked by expected value and urgency; each names its facts and links where to act | M | H.5.1 | an action without a linked fact is never listed |
| H.5.3 | Plain summary: `d10.weekly_reviewer` writes the words from the facts only (a number no fact has is held, as in X.4.1); draft until evaluated, the facts and actions show without it | M | H.5.2 | a summary with an unknown number is held |
| H.5.4 | Scheduled task kind `weekly_review` (Monday 9:00 in the brand's time zone by default), saved reports, and a notification | S | H.5.2, X.5.1 | one review per week per brand |
| H.5.5 | Page "Weekly review" (Home) | M | H.5.4 | browser test |

### EH.6 Multi-language content
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| H.6.1 | Brand languages: the languages a brand publishes in (BCP 47: `en-IN`, `hi-IN`, `ta-IN`, `te-IN`, `bn-IN`, `mr-IN`, `gu-IN`, `kn-IN`, `ml-IN`, `pa-IN`), with a glossary of terms kept as written (brand names, product names) | S | 1.4.x | a glossary term survives translation |
| H.6.2 | Language versions: an approved channel adaptation gets a translated copy (`content_translation`) by `d4.translator` (draft until evaluated), checked by QA (format limits in that script, glossary, claims unchanged); a reviewer who did not create it approves | M | H.6.1, 4.2.2, 4.4.x | a version over the format limit fails QA |
| H.6.3 | Publishing a language version through the existing publishing engine (its own idempotency key), and pages (site changes, E6.1) the same way | M | H.6.2, 5.3.x, 6.1.x | a version publishes only after approval |
| H.6.4 | Language column on Studio content and a "Languages" panel | M | H.6.2 | browser test |

### EH.7 Brand safety monitor
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| H.7.1 | Safety rules per brand: never-next-to topics (word lists kept as data), domains and apps to avoid, the brand's own handles and names | S | 1.4.x | rules are versioned |
| H.7.2 | Placements: publisher delivery reports read per ad set (twin first); each publisher matched against the rules in code; a match is a `safety_alert` with the impressions | M | H.7.1, 7.2.1 | the same report read twice alerts once |
| H.7.3 | Fake accounts: handles in brand mentions and community threads that look like the brand's (edit distance, swapped characters, extra words like "official" or "support") in code; an alert links the platform's report form for a person | M | H.7.1, 6.10.5 | the brand's own handle never alerts |
| H.7.4 | Blocking: "block this" adds the publisher to the brand's block list through the gateway (`ads.block_publishers`); below L4 a person approves | M | H.7.2, 2.4.1 | a block is never sent without a request |
| H.7.5 | Page "Brand safety" (AI controls) and alerts | M | H.7.2 | browser test |

### EH.8 AI video ads
| ID | Task | Size | → | AC |
|---|---|---|---|---|
| H.8.1 | Best posts in: candidates from the hero score (7.3.2) or the brand's top posts by engagement rate in `measurement` | S | 7.3.x | only the brand's own posts with licensed media are offered |
| H.8.2 | Video plan in code from a post: 9:16, 6 to 30 seconds, scenes from its approved copy and assets, captions above the bottom 35%, the brand's logo, no music unless licensed; a script by `d4.video_writer` (draft until evaluated) | M | H.8.1 | a plan over 90 seconds is refused |
| H.8.3 | Video generation on `MediaProvider` (asynchronous, fake first; OD-16 chooses the real one): scenes rendered, joined, stored as an asset version through the upload checks, with cost in the `model_usage` ledger | L | H.8.2, 4.2.4 | a provider failure fails the job with the reason |
| H.8.4 | The video becomes a draft adaptation for Reels and Shorts formats (QA checks duration, ratio, safe zone), then an ad creative through the paid flow (7.4.2) | M | H.8.3, 7.4.2 | a video without QA passed cannot be launched |
| H.8.5 | "Make a video ad" on a post and the video in Studio | M | H.8.3 | browser test |

**Owner must supply for live use**: the brand's order system sending `checkout_started` and referral codes (signed API, E7.6); WhatsApp marketing templates approved by Meta; Meta app grants `brand_safety_third_party_partners` and `block_list_management_v2_api_access` with Full Access tier; Google Ads developer token (Basic or Standard) for forecasts; the video provider (OD-16).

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
| **P7** E7.1 Budget ledger (task level in "Phase 7" above, with E7.8 emergency pause and E7.9 exit) | budgets, atomic reservations, committed/estimated/confirmed | E2.4.1 |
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
