# Database Schema (logical model)

Status: Phase 0 draft v0.1. ERD: `diagrams/02-erd.md`. Physical DDL is produced in Phase 1 via Alembic migrations from this model.

## 1. Conventions
- PK `id uuid` (UUIDv7). All tenant tables: `organization_id uuid not null` + RLS; brand-scoped tables add `brand_id`.
- `created_at, updated_at timestamptz`, `created_by_type (user|agent|system|connector)`, `created_by_id`.
- Versioned entities: immutable rows with `version int`, `is_current bool`, `supersedes_id`.
- Provenance columns where relevant: `source_type`, `source_ref`, `confidence_class`, `data_realm (live|demo|test)`.
- Money: `amount_minor bigint`, `currency char(3)`.
- Soft delete only where legally allowed; hard delete via data-deletion workflow.

## 2. Entities by domain (key columns only)

### 2.1 Organizations & governance
| Table | Key columns |
|---|---|
| organization | name, legal_name, plan, region, status, default_currency, data_realm |
| brand | org, name, timezone, default_language, status |
| app_user | oidc_issuer, oidc_subject, email, name, status (global, no RLS; reachable by tenants only via membership) |
| membership | org, user, role, brand_ids[] (NULL = all brands), status |
| invitation | org, email (lower case), role, brand_ids[] (NULL = all brands), token_hash (SHA-256 of the single-use secret; the secret is shown once and never stored), invited_by, status (pending/accepted/revoked; at most one pending per address, partial unique index), expires_at (7 days), accepted_by/accepted_at, revoked_at. Kept, never deleted (P1, 1.2.5) |
| data_export | org, requested_by, status (queued/running/ready/failed; one queued or running per org, partial unique index; shown as expired once a ready one passes expires_at), storage_key (write-once ZIP under `exports/`), sha256, size_bytes, tables jsonb (rows per table), error (a safe reason), finished_at, expires_at (7 days). Kept, never deleted (P1, 1.7.2) |
| org_deletion | org, requested_by, status (scheduled/cancelled/purging/purged; one scheduled or purging per org, partial unique index), reason, purge_after (30 days after the request), cancelled_by/cancelled_at, purged_at. Kept after the purge with the audit log (P1, 1.7.2) |
| role / permission | **v1: static matrix in code** (`mos/iam/permissions.py`), role stored on membership. Tables for custom roles arrive in P9 (E9.1). |
| policy_set | Built (P2): org, version (UNIQUE per org), rules jsonb (a validated rule set; each rule carries its own scope, condition, effect and mode), note, created_by/at, superseded_at (one current per org, partial unique index). Versioned as a whole so `action_request.policy_version` names exactly the rules a decision saw. The app role may only insert and set `superseded_at` |
| autonomy_setting | org, brand?, department?, channel?, action_type? (NULL = any), level 1–5, reason, set_by, created_at, superseded_at (a change adds a row and supersedes the old one; no DELETE grant). No matching row = L1 |
| pause_switch | org, scope_type (org/brand/department/channel/campaign), brand_id?, scope_key? (department, channel or campaign id; shape checked in the DB), reason, activated_by/at, released_by/at, release_reason. Released, never deleted |
| platform_pause | the operator's global pause: reason, actor, activated_at, released_at/by, release_reason. Not tenant data; the app role has SELECT only and `mos pause-global` / `resume-global` write it |
| approval | org, brand, action_request_id (UNIQUE: one per `needs_approval` decision), required_permission, payload_hash (the decided content), status (pending/approved/rejected/expired/void; a reason is required to reject or void), expires_at (48 h), decided_by (people only; expiry and void are the system's), decided_at, comment. The app role may update only the decision columns; no DELETE |
| action_request | org, brand, requester_type (user/agent), requester_ref, department, channel?, action_type, target_ref, payload jsonb, payload_hash, estimated_cost_minor? + currency, idempotency_key UNIQUE per org, decision, reasons jsonb (step, code, message), autonomy_level, policy_version, policy_dry_run jsonb (what dry-run rules would have done), workflow_id, task_id. Append-only in v1; execution status and outcome arrive with execution tokens (2.5.1) |
| action_execution | org, action_request (UNIQUE: each execution token is single-use), status (executing/succeeded/failed/unknown), platform_ref, verified (required once succeeded), verification_detail, error, raw_storage_key + raw_sha256 (platform answer kept unchanged), started_by, started/finished_at. No DELETE grant |
| audit_event | org, actor, action, entity_type/id, before/after hash, prev_hash, hash (chain), trace_id. Append-only, partitioned monthly |
| integration_account | org, brand, platform, channel, account_ref (UNIQUE per brand and platform), display_name, data_realm (demo for simulated connectors), status (connected/expired/error/revoked), data_source_id (the measurement source its syncs fill), connected_by/at + connect_action_id, revoked_by/at + revoke_action_id, last_error, credential_id (composite FK to the sign-in it reads with; cleared on revoke). No secrets; revoked, never deleted |
| integration_sign_in | org, brand, platform, provider, started_by (only they can complete it or connect from it), status (started/signed_in/failed/expired), state_hash (SHA-256 of the single-use state; the state itself is never stored), code_verifier (PKCE; only while started), scopes requested, expires_at (10 min to return; 30 min to choose accounts), signed_in_at, credential_id (the sealed grant; cleared when it is deleted), accounts jsonb (what the provider listed), error. Kept, never deleted |
| integration_credential | org, brand, provider (google/meta: one sign-in, possibly several accounts), kind (oauth2), key_provider (aws_kms/local), key_id, wrapped_key, nonce, ciphertext (the sealed secret; never in the clear, ADR-021), scopes, expires_at, has_refresh_token, version (up on each refresh), stored_by (null when the worker refreshed), subject_hash (whose grant it is: HMAC-SHA256 of the provider's user id under `MOS_SIGN_IN_SUBJECT_KEY`; null when unknown; migration 0035). Replaced on refresh; deleted once no account uses it. `mos_sign_in_holders(provider, subject_hash, except_id)` (SECURITY DEFINER, executable by `mos_app` only) counts the other sign-ins of the same person in every organization and returns nothing else |

### 2.2 Business intelligence
| Table | Key columns |
|---|---|
| company_profile | org/brand, business_model, industries[], markets[], languages[], sales_channels[], usp, swot jsonb, seasonality jsonb, version |
| product | brand, sku, name, category, price_minor, currency, unit_cost_minor?, margin_pct?, availability, inventory_source |
| market | brand, country, region, language, currency, status |
| audience_segment | brand, name, definition jsonb (schema-limited), journey_stage, source, status |
| audience_insight | segment, statement, evidence_grade, sources[] |
| competitor | brand, name, domains[], social_handles jsonb |
| guideline_section_version | brand, section (17 fixed), version, status (confirmed/ai_proposed/rejected), is_current, content jsonb, rationale, source_refs, decided_by/at. Partial unique index: one current confirmed row per section |
| company_profile_version | brand, version, is_current, content jsonb (validated schema), created_by. Partial unique index: one current per brand |
| approved_claim | brand, claim_text, evidence_refs[], valid_from/to, markets[], status |
| knowledge_document | brand, title, source_uri, mime, storage_key, checksum, trust (internal/external_untrusted) |
| knowledge_chunk | document, ordinal, text, embedding vector, embedding_model |
| verified_business_fact | brand, key, value jsonb, confirmed_by, confirmed_at, source_ref, version |
| research_source | brand, kind (reference, knowledge_document, metric_calculation, web_page, search_query_report), title, url, publisher, retrieved_at (required), content_hash, excerpt, knowledge_document_id, metric_calculation_id, search_query_report_id (required exactly for its kind, migration 0048), snapshot_storage_key and text_storage_key (a web page: the bytes as fetched and the text read from them; required with url and content_hash), max_grade (fixed when recorded), data_realm, created_by. Append-only (built in P3 3.1.1 to 3.1.3, migrations 0037–0039) |
| research_capture | brand, url (the requested page, normalized), status (requested, captured, refused, failed), reason (code) and detail, source_id (the web_page source once captured), requested_by, created_at, finished_at. At most one waiting request per URL and brand (partial unique index). Never deleted (built in P3 3.1.3, migration 0039). site_read_id names the site read a page belongs to (3.2.1, migration 0050) |
| research_site_read | An owner's read of the brand's own website (P3 3.2.1, migration 0050): domain (host, lower case, without "www."), max_pages (1–50, checked), status requested, reading, read or failed (needs reason), reason and detail, sitemaps (those read), pages_listed, requested_by, created_at, finished_at (set exactly when read or failed). At most one requested or reading per brand (partial unique index). Never deleted by the app |
| research_profile_draft | A request for guideline proposals from a site read (P3 3.2.1, migration 0051): site_read_id (same brand, composite FK), status requested, drafting, proposed (needs agent_execution_id) or failed (needs reason), requested_by, workflow_instance_id, agent_execution_id, summary, gaps, confidence, proposals (JSONB: section, text, rationale, citations, warnings, guideline_id of the AI-proposed guideline section version), reason, finished_at. At most one requested or drafting per brand (partial unique index). Never deleted by the app |
| research_finding | brand, topic, summary, relevance 0–1, evidence_grade A–D (no stronger than its best source's max_grade: reference C, document B, KPI calculation A when measured or calculated, B when provisional, C for estimates and proxies, D for forecasts), status active/archived (never deleted; archive needs a reason), data_realm (demo or test when any source is), created_by. A deferred constraint trigger refuses a finding with no source at commit. proposed_by_execution_id (migration 0046): the research agent's run when a person accepted its proposal |
| research_question | A person's question for the research agent (P3 3.1.5, migration 0046) or the keyword analyst (3.1.6, migration 0049): question, agent_key (d2.market_researcher or d2.keyword_analyst, checked), status requested, researching, answered (needs agent_execution_id) or failed (needs reason), requested_by, source_ids (1–30, checked), workflow_instance_id, agent_execution_id, summary, gaps, confidence, proposals (JSONB: the agent's findings, each with issues and status pending, accepted with finding_id, or rejected with a note; decided_by, decided_at), reason, data_realm, finished_at. Never deleted by the app |
| research_finding_source | finding, source (same organization and brand by composite FKs), ordinal, locator, quote. Append-only |

### 2.3 Marketing planning
| Table | Key columns |
|---|---|
| business_objective | brand, name, category, priority, raw_weight, normalized_weight, weight_set_version, timeframe, constraints jsonb |
| kpi_definition | key, version, formula_ref, unit, direction, classification_default, effective_from (global registry; org-specific extensions allowed) |
| kpi_target | objective, kpi_definition_id+version, baseline_value, baseline_period, target_value, floor_value?, period |
| marketing_strategy | One row per version: brand, period_start and period_end (both included), version (per brand and period), title, summary, pillars jsonb ([{key, name, description, mix_target_pct}]; targets on every pillar or none, totalling 100), objective_ids uuid[] (checked by the service), status (draft, in_review, approved, superseded), data_realm, based_on_id (the version it was copied from), created_by type and id, submitted_at/by, review_note, approved_at/by, superseded_at/by. One draft or in-review and one approved version per brand and period (partial unique indexes); trigger `marketing_strategy_immutable` refuses any change to an approved or superseded version except approved → superseded. Never deleted (built in P3 3.4.1, migration 0041) |
| campaign | brand, parent_id? (same brand, composite FK; at most 4 levels, no cycles, inside the parent's dates, checked by the service), name, campaign_type (always_on, launch, seasonal, promotion, brand_building, performance, other), description, start_date, end_date? (included; none = open-ended), status (planned, active, on_hold, completed, cancelled), status_reason (required on hold or cancelled), objective_ids uuid[], kpi_keys text[] (KPI registry keys), strategy_id? (an approved version, composite FK), data_realm, created_by type and id. Cancelled, never deleted (built in P3 3.4.1, migration 0042). Budget link comes with budgets |
| content_pillar | brand, name, mix_target_pct |
| content_opportunity | brand, topic, description, risks jsonb, audience_fit / effort / risk_level (a person's 1–5 ratings, NULL = not assessed), status (new, accepted, rejected with status_reason, planned), data_realm (demo when the organization or a linked finding is), created_by type and id; the latest score: score_status (ok, unavailable with score_reason), score (0–100 points), coverage, score_breakdown jsonb (per factor: status, value 0–1, weight, contribution, reason, basis), scoring_model_version (`opportunity-score@1`), weights_version (0 = defaults), objective_weights_version, scored_at. Rejected, never deleted (built in P3 3.3.1, migration 0040). proposed_by_execution_id (migration 0047): the opportunity analyst run whose candidate a person accepted (such an opportunity must link a finding) |
| opportunity_suggestion | A person's request for the opportunity analyst (P3 3.3.3, migration 0047): focus, status requested, analysing, answered (needs agent_execution_id) or failed (needs reason), requested_by, finding_ids (the active findings given, 1–50, checked), workflow_instance_id, agent_execution_id, summary, gaps, confidence, candidates (JSONB: topic, description, risks, finding/objective/segment ids, issues, warnings, status pending, accepted with opportunity_id, or rejected with a note; decided_by, decided_at), reason, data_realm, finished_at. Never deleted by the app |
| opportunity_objective / opportunity_audience / opportunity_finding | links from an opportunity to the objectives it serves, the audience segments it is for and the research findings behind it (composite keys keep them in the organization; findings also in the brand). Replaced when a person edits the links (3.3.1) |
| opportunity_weight_set | brand, version (from 1), is_current, raw jsonb (factor → 0–100), normalized jsonb (factor → decimal, sums to 1), created_by. Immutable versions, like objective weights (3.3.1) |
| calendar_entry | brand, topic, brief, objective_id (required; an active objective of the brand when linked), kpi_key (required; registry key), campaign_id? (open, its dates include the planned day), strategy_id? + pillar_key? (together: a pillar of an approved strategy covering the day), audience_segment_id?, opportunity_id? (not rejected), channel and format (`mos.planning.calendar.CHANNEL_FORMATS`), planned_at (instant) + timezone (the brand's IANA zone it was planned in), status (idea, planned, in_production, ready, cancelled), version (bumped by every revision), data_realm, created_by type and id. Cancelled, never deleted by the app (built in P3 3.5.1, migration 0043). master_content_id and adaptation_id come with content (P4), channel_account with publishing |
| calendar_entry_revision | One row per change of an entry: version (the entry's after the change; unique per entry), change (created, edited, status), changed_fields, before (NULL on creation) and after (snapshots), reason (required for edits; the service also requires one to cancel), actor_type user or agent with user_id or agent_execution_id (exactly the one; checked in the DB), proposal_id? (the agent's proposal the change carries out, migration 0044). Append-only for the app role (P3 exit 4; migration 0043) |
| calendar_change_proposal | An AI agent's change to an entry (P3 3.5.3, migration 0044): entry and the base_version the agent saw, kind edit (changes: fields and proposed values as JSON) or status (target_status), reason, agent_execution_id and agent_ref (`<id>@<version>`), action_request_id (the Action Gateway decision, `calendar.revise_future`, unique), status pending, applied (by the agent, allowed by the gateway), accepted or rejected (decided_by and decided_at set, checked in the DB), or refused (the gateway denied it), note. Never deleted by the app |
| monthly_plan | A month of calendar entries drafted by the CMO monthly planner (P3 3.4.3, migration 0045): month (first day, checked), entries_wanted 1–60, constraints, requested_by, status requested, drafting, escalated (items still break the calendar rules after one retry), proposed (waiting for a person), applied, rejected, refused (the gateway denied `calendar.plan_month`) or failed (the planner could not run), workflow_instance_id, attempts 0–2, planner_execution_id, summary, items (JSONB: the planner's items, each with its issues and, once made, entry_id), review (the Brand Guardian's verdict and issues), action_request_id, reason, decided_by and decided_at (only when applied or rejected, checked in the DB), note, data_realm. One plan at a time is drafted per brand and month (partial unique index on requested/drafting). Never deleted by the app. calendar_entry gains plan_id (FK to the plan an entry came from) |

### 2.4 Creative & distribution
| Table | Key columns |
|---|---|
| master_content | brand, campaign, concept, core_message, claims[], cta, audience, status, version |
| creative_asset | Built in P4 4.3.1 (migration 0052): brand, kind (image, logo, video, template; images and logos are uploaded for now), title, tags (lower case, at most 20, GIN index), status active or archived (never deleted), data_realm, created_by type and id |
| asset_version | Built in P4 4.3.1 (migration 0052): asset (same brand, composite FK), version (unique per asset), origin uploaded, generated (needs `generation`) or rendered, status awaiting_upload → verifying → stored, duplicate (names `duplicate_of_id`, same brand), rejected, quarantined or failed (these need a reason), filename, declared and detected type, size, storage_key, editable_source_storage_key, sha256 (required when stored; unique per brand among stored versions), phash (64-bit dHash, hex), width, height, duration_ms, similar_to (kept versions within 6 bits), generation (provider, model, inputs hash), cost_nanos (USD, ≥ 0), scan status, engine and signature, created_by, created_at, verified_at. Never deleted by the app |
| asset_license | asset, licensor, terms, scope, expires_at, proof_storage_key |
| channel_adaptation | master_content, channel, format, mode (reuse/minor/convert/redevelop/original), copy, asset_version_ids[], status, version |
| qa_review | subject_type/id, subject_version, stage, reviewer_type/id, checks jsonb, result (pass/fail/warn), blocking |
| channel_account | brand, platform, external_account_id, display_name, capability_profile_version, status, token_status |
| channel_capability_profile | platform, version, profile jsonb, verified_at, doc_refs[] |
| publication | adaptation, channel_account, scheduled_for, status, external_post_id, external_url, published_at, verified_at, idempotency_key UNIQUE |
| messaging_contact | brand, channel (whatsapp/email), address_hash, encrypted_address, consent_status, consent_source, consent_at, opted_out_at |
| message_template | brand, channel, external_template_id, category, language, body, status (pending/approved/rejected) |
| publishing_attempt | publication, attempt_no, request_hash, response_code, response_body_ref, error_class, at |

### 2.5 AI orchestration
| Table | Key columns |
|---|---|
| agent_definition | key, version, definition jsonb, status (global) |
| agent_configuration | org, agent_key, overrides jsonb, version |
| workflow_definition | key, version, graph jsonb |
| workflow_instance | Built (P2): org, brand, definition key+version, temporal_workflow_id (unique), state, held_from (state to resume to), state_reason, trigger_type, trigger_ref, parent_id (same org), created_by, version (optimistic lock), timestamps. RLS; app may insert and update, never delete |
| task | Built (P2): org, brand, workflow_instance (same org), key (unique per workflow), agent_key (pinned `<id>@<version>`), input (validated against input_contract; both or neither, migration 0020), depth (1–6), revisions (max 3), state, held_from, state_reason, created_by, version. Outputs are in agent_execution (task_id). Planned: assigned_at, attempts, cost_minor. RLS; no delete |
| task_dependency | Built (P2): org, task_id, depends_on_task_id (both same org, not self). A task can only depend on tasks that already exist, so the graph has no cycles. Append-only |
| outbox_event | Built (P2): org, brand, event_type, version, entity_type, entity_id, actor_type, actor_ref, data (ids and states only), occurred_at, relayed_at. Written in the same transaction as the change; append-only for the app. The relay (`mos_relay`) sets `relayed_at` once; partial index `ix_outbox_event_pending` on pending ids |
| agent_execution | task, agent_id+version, definition_hash (prompt and limits), runtime template+version, input/output contracts, input_hash, status (succeeded, escalated, failed, blocked) + reason, escalated_to, output jsonb (validated only), generation_id (model, tokens and cost live in model_usage), cost_nanos, cost_limit_nanos, over_limit, latency_ms, trace_id; steps, generation_ids, tool_calls (tool and outcome only), validation (versioned issues; the output is also kept when checks blocked it), checks (hybrid template only: deterministic findings and what merging changed). Built in P2 (migrations 0015, 0017, 0018, 0019), append-only. Unique (organization_id, id) since migration 0043, for composite FKs from calendar revisions |
| model_usage | Built (P2): org, brand, generation_id + attempt, task_type, provider, model, effort, routing_version, status (succeeded, refused, invalid, failed, rejected; invalid = structured output that did not validate, migration 0011), error kind and detail (no prompt text or answer values), stop reason, refusal category, input/output/cache-write (5m, 1h)/cache-read tokens, `cost_nanos` (ADR-018) + currency, price_version, provider request id, latency, requester, attribution (department, agent_ref, task_id, workflow_instance_id, workflow_key; nullable, migration 0026, backlog 2.7.1), created_at. Append-only, RLS. Monthly partitions deferred like metric_observation |
| model_quota | Built (P2): org (FK), period (day, month), limit_minor + currency (USD only until FX), reason, set_by, created_at. Append-only: the newest row per period applies, earlier rows are history; no row means the platform default (settings). RLS |
| model_transcript | Built (P2): org, brand, usage_id (composite FK to model_usage, unique), system, messages (JSONB role + text), answer, structured, redactions (counts by kind), redaction_version, truncated, created_at. Every text is redacted before it is stored. Append-only for the app; retention 18 months (§4). RLS |
| agent_evaluation | agent_key+version, eval_set, metrics jsonb, passed |

### 2.6 Commercial operations
| Table | Key columns |
|---|---|
| ad_account | brand, platform, external_id, currency, timezone, status |
| ad_campaign / ad_group / advertisement | ad_account, external_id, objective, status, daily_budget_minor, creative refs |
| budget | org/brand, scope (annual/quarter/month/day/channel/campaign/experiment/ai_production), period, limit_minor, currency, protected bool, hard bool |
| budget_reservation | budget, action_request_id, amount_minor, status (held/committed/released/expired), expires_at |
| spend_record | budget?, ad_account, period_date, amount_minor, kind (committed/estimated/confirmed), source, sync_run_id |
| conversion | brand, source, external_id, event_type, value_minor, occurred_at, dedup_key |
| order | brand, external_id, customer_ref (pseudonymous), revenue_minor, margin_minor?, refunds_minor, occurred_at |
| attribution_record | conversion/order, model, touchpoint_ref, credit_fraction, method, confidence |

### 2.7 Measurement & learning
| Table | Key columns |
|---|---|
| data_source | org, brand, kind (manual/simulated/ga4/search_console/meta_insights), name, channel, account_ref, connector (platform key when a connector fills it; uploads refused), status, data_realm (simulated ⇒ demo), settlement_days, freshness_sla_hours, last_synced_at (last successful sync; a connector sync with nothing new counts; migration 0024), stale_alerted_at (set while a stale alert is open; migration 0025) |
| sync_run | data_source, window_start/end, status, idempotency_key (unique per source), records, raw_storage_key + raw_sha256 + raw_size_bytes (required when succeeded; raw payload written once), started/finished |
| metric_observation | org, brand, data_source, sync_run, metric_key, channel, entity_type/id, period_start/end, grain, value numeric? (money in minor units with currency), value_status (present/missing/withheld; value present exactly when status is present), dimensions, data_realm, supersedes_id (unique: a row is corrected once). Append-only (app role has INSERT/SELECT only). Composite FK `(org, data_source, data_realm)` pins every row to its source's realm |
| metric_calculation | org, brand, kpi_key+version, scope jsonb, period, status (ok/unavailable), value?, unit, currency, classification, reason (required when unavailable), notes, inputs jsonb (observation ids, summed inputs, context), provisional, data_realm, computed_by, computed_at. Append-only |
| search_term | org, brand, term (case-folded, single spaces, 2–100 characters; one active row per term and brand), created_by, created_at, archived_at + archived_by (together). Archived, never deleted (P3 3.1.6, migration 0048) |
| search_query_report | org, brand, period, data_source_id?, data_realm, terms (the brand's terms when computed), rows (top 200 queries: query, clicks, impressions, ctr, position, days, branded), totals (all, branded, non_branded; the last two null without terms), days_with_data, source_ids, provisional, notes, content_hash (SHA-256 of what it states), computed_by, computed_at. Append-only (P3 3.1.6, migration 0048) |
| experiment | brand, hypothesis, evidence, design jsonb, primary_kpi, secondary_kpis[], sample_size_required, start/end, status |
| experiment_result | experiment, arm, metrics jsonb, effect, ci_low, ci_high, p_or_posterior, conclusion |
| learning_record | brand, statement, evidence refs, status (hypothesis/validated/refuted), scope |
| optimization_decision | brand, kind, proposal jsonb, rationale, data_refs, weights_version, expected_outcome, observed_outcome, action_request_id |
| performance_alert | brand, kpi, rule, severity, status |

## 2.8 Isolation mechanics (implemented in migration 0001)
- DB roles: schema owner (migrations), `mos_app` (DML only; the app logs in as a member of it) and `mos_relay` (migration 0023; the outbox relay logs in as a member of it). `mos_relay` reads `outbox_event` across organizations (policy `relay_read`) and may set `relayed_at` once, from NULL to a time (column grant plus policy `relay_mark`); it has no other table. `mos_purge` (migration 0032; the orchestration worker's organization purge logs in as a member of it) has SELECT and DELETE on every tenant table except `audit_event` and `org_deletion`, and no right on `organization` or any global table; RLS still confines it to the organization its session is set to. Each new tenant table must call `mos.core.rls.grant_purge` (a test fails otherwise, and the purge refuses to start). `mos_platform` (migration 0033; the platform admin API logs in as a member of it) reads `organization`, `brand`, `membership` and `org_deletion` across organizations (policies `platform_read`), may update only `organization.status` and `updated_at` between `active` and `suspended` (column grant plus the restrictive policy `platform_status`), and has SELECT and INSERT on `audit_event` within the organization its session is set to; nothing else. `mos_auditor` (migration 0034; the scheduled audit chain check logs in as a member of it) reads `organization` and `audit_event` across organizations (policies `auditor_read`) and nothing else: no other table, no writes.
- `mos_current_org()` / `mos_current_user()` read transaction-local settings; empty → NULL → no rows.
- Every tenant table: `ENABLE` + `FORCE ROW LEVEL SECURITY`, policy `tenant_isolation` (USING and WITH CHECK).
- `organization` and `membership` add SELECT-only policies so a user can list their own orgs.
- Brand-scoped child tables use the composite FK `(organization_id, brand_id) → brand(organization_id, id)` because plain FKs bypass RLS.
- `audit_event`: `mos_app` has SELECT, INSERT only.

## 3. Indexing and partitioning (initial)
- `(organization_id, brand_id, …)` leading on all hot tables.
- `metric_observation (org, brand, data_realm, metric_key, period_start)`; BRIN on `period_start`. Monthly partitions are deferred until volume needs them (the table is append-only, so converting is a copy, not a rewrite).
- `audit_event` monthly partitions; no UPDATE/DELETE grants.
- `publication (idempotency_key)` and `action_request (idempotency_key)` unique.
- HNSW index on `knowledge_chunk.embedding` with org filter (partial or partitioned by org for large tenants).

## 4. Retention (defaults, configurable)
Raw sync payloads 13 months; audit 7 years; agent prompts/outputs 18 months (redacted); demo realm data purged on demand; deleted-org data purged 30 days after request except legal holds (built in P1 1.7.2: stored files, then every tenant row; kept are the audit log, the `org_deletion` row and a nameless `organization` row marked `deleted`; legal holds are not built yet). Those kept records go 10 years after the purge (decided 2026-12-14): the daily `AuditRetention` workflow lists due organizations with `mos_retention_expired_orgs()` and removes each one's audit log, deletion requests and tombstone with `mos_end_retention()` (migration 0036, SECURITY DEFINER, callable by `mos_purge` only), which does nothing unless the session's organization was purged more than 10 years ago. The purge role has no rights of its own on those three tables. A live organization's audit log keeps the 7-year default above, which is not enforced by a job yet.

## 5. Backups
PITR (WAL) with 14-day window, daily snapshot to separate account/region, quarterly restore drill (TESTING_STRATEGY.md).
