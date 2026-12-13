# Project Status

Last updated: 2026-12-13 · Current phase: **P1 Platform foundation (code complete; staging deploy waiting on AWS access) and P2 Orchestration & measurement (started)**. P0 docs merged in PR #1. P1 work is a stack of small PRs (#2 → … → #15) and P2 continues the stack (#16 → … → #61 → …); merge them in order.

## Completed
| Item | Verification |
|---|---|
| PRD restated as numbered requirements with traceability | PRODUCT_REQUIREMENTS.md |
| All 21 Section 28 documents drafted | `docs/` + root |
| Diagrams: system, ERD (4), agents, workflow + state machine, governance, ads optimization, navigation, phase dependencies | `docs/diagrams/*.md` (Mermaid source) and `docs/diagrams/rendered/*.svg`. All parsed and rendered by mermaid-cli 11 |
| Dependency-based backlog: P1–P2 to task level with acceptance criteria, P3–P9 to epic level | ENGINEERING_BACKLOG.md |
| Phase acceptance criteria | DEVELOPMENT_ROADMAP.md |

## Current
- P2 PR "pause switches page" (stacked on task graphs carry on): backlog 2.4.2, the UI part (acceptance: < 5 s effect).
  - Pause switches page (new nav entry): active pauses with who paused them and why, and for owners and admins forms to pause the whole organization, this brand, a department or a channel (this brand or every brand), and Release on each pause. A status pill in the sidebar of every brand page says whether agents can act (Agents can act, Partly paused, Paused: this brand or whole organization or whole platform) and links to the page.
  - Releasing a pause now needs MFA step-up (`governance.pause_release`), because it lets agents act again; pausing never does.
  - Verified: the governance API tests (release refused without a second factor with nothing changed, then accepted), 3 web unit tests, 1 browser test (pause organic social for this brand, an agent's post through the real gateway is denied straight away, pause the organization, release it after confirming a second factor). Full API suite: 1,053 passed; web: 74 unit tests, 19 browser tests.
  - Not yet: the break-glass URL (next), campaign pauses in the page (no campaigns until P5), the "also pause on platform" option for ads (P5).
- P2 PR "task graphs carry on" (stacked on live updates): finishes what 2.2.3 left to the relay. A run carries on by itself after a review and when it is resumed.
  - A `TaskGraph` claims its workflow instance on its first round (`temporal_workflow_id`, audited); runs another workflow drives are left alone. Outbox events about a claimed run name its graph as `driver`.
  - The outbox relay wakes the graph (signal-with-start, `graph_changed`) when a task is approved or moves on, a task fails, is rejected or cancelled, a task is added, or the run is resumed from a hold. A running graph reads its graph again before ending; an ended one starts again.
  - Verified: 17 tests of which events wake which graph, 2 database tests (claiming, events naming the driver, one audit; a weekly-review run is left alone), 1 against the Temporal dev server (a paused run's graph stops at once; resuming runs the first task; approving it runs the second, with no one restarting anything; run 3 times). Full API suite: 1,053 passed.
  - Not yet: keeping a graph's own limits across restarts (they fall back to the defaults, which are stricter), a page to review a task's output (task reviews happen in workflows only, such as the weekly review's Brand Guardian).
- P2 PR "workflow live updates" (stacked on workflow runs): backlog 2.2.6, second part (acceptance: live via SSE).
  - `GET /orgs/{o}/brands/{b}/workflows/events` streams server-sent events from the organization's Redis stream (written by the outbox relay), filtered to the brand or one run: what changed (type, run, entity, state), never the event's data. A new listener starts at now; a reconnect continues after `Last-Event-ID`. Each connection ends after `MOS_EVENTS_STREAM_SECONDS` (300) so access is checked again; idle ones send comments every 15 seconds. No database connection is held while streaming.
  - Stream reading and publishing moved to `mos.outbox.stream`, shared by the relay and the API. Agent execution events now carry their workflow run.
  - Web: the Workflows list and a run's page show "Live" and re-render when events arrive (once per burst); the web server passes the stream through with the session's token, so the browser never holds it.
  - Verified: 5 API tests (framing, filtering by brand, run and event type, replay after an id in order, a new listener starts at now, isolation), 3 web unit tests, 1 browser test (a task moved outside the browser shows on the run's page and the list without a reload; also passed with 2-second connections, so reconnects work). Full API suite: 1,032 passed; web: 71 unit tests, 18 browser tests.
  - Not yet: live updates on other pages (approvals, integrations), a relay lag metric.
- P2 PR "workflow runs" (stacked on autonomy settings): backlog 2.2.6, first part (list, DAG view, pause/resume; live updates follow).
  - API: `GET /orgs/{o}/brands/{b}/workflows` (runs by status, newest first, task counts per state), `GET …/workflows/{id}` (tasks by depth with their dependencies, agent runs, spend in exact nanos and last outcome), `POST …/pause` and `…/resume` (`governance.manage`, a reason to pause, refused if the run changed since it was shown). Pausing and resuming are state machine transitions with audit and outbox events; a paused run starts no new tasks.
  - Web: Workflows page (new nav entry) with tabs All, Running, Paused or blocked, Ended; a run's page shows the task graph in columns by depth and, for owners and admins, Pause and Resume.
  - Verified: 7 API tests (listing and filters, the graph with dependencies and spend, brand and organization isolation incl. brand-limited members, pause/resume with audit and outbox events, stale versions, refused moves, permissions), 5 web unit tests, 1 browser test (a seeded weekly-review-shaped run: graph, pause with a reason, resume, tabs). Full API suite: 1,027 passed; web: 68 unit tests, 17 browser tests.
  - Not yet: cancelling a run from the page, filtering by workflow type.
- P2 PR "autonomy settings" (stacked on MFA step-up): backlog 2.4.3 (acceptance: resolution rules tested).
  - Resolution moved into one pure function (`mos.governance.autonomy`) that the gateway and the new preview share. The preview lists every place whose effective level would move, with what agents may do before and after and whether it unlocks more.
  - `POST /governance/autonomy/preview` and `PUT /governance/autonomy`: raising any effective level needs the preview's hash (so the person saw exactly what it unlocks; a preview made stale by another change is refused) and MFA step-up. Lowering applies at once; the same level again changes nothing. Brand-limited admins change only their brands.
  - Autonomy page (new nav entry): current levels, the five levels explained, a form to preview a change by brand, department, channel and action, and the acknowledgement to raise.
  - Verified: 18 API tests (resolution incl. the lowest-wins rule for public-facing actions, behaviour per level, preview contents and grouping, digest goes stale, acknowledgement, stale previews, step-up, permissions, validation, other organizations); existing gateway and approval tests now set levels through the preview. 3 web unit tests, 1 browser test (raise organic social to L3 with acknowledgement and step-up, then lower Instagram to L2 without). Full API suite: 1,020 passed; 16 browser tests.
  - Not yet: removing a setting (back to inherited), promotion suggestions and automatic demotion (AUTONOMY_POLICY §6 and §7), routine checks that make L4 differ from L3.
- P1 PR "MFA step-up" (stacked on cost attribution): backlog 1.2.8 (acceptance: step-up required on sensitive endpoints).
  - The API reads `auth_time`, `acr` and `amr` from access tokens and asks for a sign-in with a second factor in the last 5 minutes before: raising a model spend limit, saving a new policy version, granting the owner, admin or approver role. It answers with the RFC 9470 challenge, only once the change is otherwise valid and allowed, and saves nothing without it. Which `acr`/`amr` values mean MFA is configuration, because the provider is not chosen yet (OD-06 must issue `auth_time` and `acr` or `amr` in access tokens).
  - Web: forms show "Confirm it's you"; sign-in runs again with `prompt=login`, `max_age` and the configured `acr_values`, then returns to the page. Local and CI sign-in takes any six digits as the second factor. Owners can now change the daily and monthly spend limits on the Costs page.
  - Verified: 17 API tests (the rule incl. clock leeway and stale sign-ins, the challenge header, token parsing, each sensitive endpoint refused then accepted with nothing saved in between, authorization before step-up, providers that use `acr`), existing quota, policy and member tests updated to step up, 6 web unit tests, 1 browser test (raise refused, confirm with a code, raise saved, lowering without). Full API suite: 1,002 passed; 15 browser tests.
  - Not yet: the IdP-side MFA enforcement for privileged roles (configured at the provider once OD-06 is decided), recording the step-up in audit events, step-up for break-glass (pause release has it since the pause switches PR).
- P2 PR "cost attribution" (stacked on scheduled syncs): backlog 2.7.1 (acceptance: totals reconcile with the ledger).
  - Every `model_usage` row records what its cost is attributed to: department and agent (from the agent definition), task, workflow instance and workflow definition (migration 0026). The agent runtime sets them on every call; agent tasks add the workflow.
  - `GET /orgs/{o}/costs` sums the ledger for a period of UTC days by department, agent, workflow, task type, model, brand, requester or day, per currency, in exact nanos. Unattributed calls are their own line. Members limited to brands see only those brands' calls.
  - Costs page (`/o/{o}/b/{b}/costs`, new nav entry): the report for this brand or the whole organization with shares, calls, attempts and tokens, and the daily and monthly spend limits.
  - Verified: 4 API tests (attribution written by an agent task; for every grouping the lines add up to the totals and the totals equal the ledger's sum; brand-limited members; period checks; other organizations), 4 web unit tests (exact nanos formatting, shares, labels, period fallback), 1 browser test (an agent task run as the worker would shows under its department, agent and brand). Full API suite: 985 passed; web: 54 unit tests, 14 browser tests.
  - Not yet: campaign attribution (campaigns arrive in P5), media, platform-fee and infrastructure costs, a cost-per-output rollup, CSV export.
- P2 PR "scheduled syncs" (stacked on source freshness): backlog 2.6.7, second part (stale alerts), and the scheduled syncs INTEGRATION_MATRIX promised for 2.2.x.
  - `AccountSync` workflow per connected account: every 6 hours (the connector's `sync_interval_hours`) it syncs the latest complete days, back over the settlement window, as `IntegrationSync` children, then reviews the source's freshness. One `measurement.source.stale` alert per stale spell (a source that never synced counts from its creation) and `measurement.source.resolved` when it ends (`data_source.stale_alerted_at`, migration 0025), each audited. Expired accounts are reviewed, not synced; a revoke ends the run.
  - Integrations now emit `integration.connected` / `revoked` / `expired` outbox events. The relay starts `AccountSync` on connect (signal-with-start) and signals it on revoke and expiry, so it reacts at once.
  - Verified: 3 tests on the database (the next sync's window and settlement, expired accounts, one alert per spell, resolved on sync and on revoke, integration events), 2 against the Temporal dev server (the relay starts syncs on connect and a relayed revoke ends them; an account that cannot sync raises one stale alert over several rounds and through continue-as-new). Run 3 times. Full API suite: 981 passed.
  - Not yet: notifications for alerts (email, in-app), per-account sync settings, ECS services for workers and the relay (OD-09), backfill of older history on connect.
- P2 PR "source freshness" (stacked on the outbox relay): backlog 2.6.7, first part (acceptance: stale badge).
  - `data_source.last_synced_at` (migration 0024, filled from earlier runs): set by every new sync run and by a connector sync that finds nothing new (audit `measurement.sync_run.unchanged`); a retried upload leaves it alone. `mos.measurement.freshness` turns it and the SLA into `fresh`, `stale` (with `stale_since`), `never_synced` or `no_sla` when read. Connected accounts' sources take the connector's SLA (36 hours).
  - API: sources (list, create, explain) carry `last_synced_at`, `freshness` and `stale_since`. Web: a freshness badge and a sentence per account on Integrations and per source in the Inspector, and a "Stale data" warning on a KPI result fed by a stale source.
  - Verified: 3 API tests (the rule; uploads: never synced, fresh, stale after the SLA, a retry stays stale, explain, no SLA; connector: SLA from the connector, a sync with nothing new makes it fresh again), 4 web unit tests, and browser tests (an account goes never synced → fresh → stale after 40 hours → fresh after a sync with nothing new; the Inspector shows fresh). Full API suite: 976 passed; web 50 unit, 13 e2e passed.
  - Not yet: alerts when a source goes stale (with scheduled syncs, next PR), editing a source's SLA, freshness on MetricValue itself, the decision engine's sufficiency gate (P8).
- P2 PR "outbox relay" (stacked on the task graph): finishes backlog 2.2.2 (outbox delivery) and connects 2.2.4 (approval signals) in production.
  - `python -m mos.cli outbox-relay` (`mos.orchestration.relay`): pending events, oldest first, go to the organization's Redis stream `mos:events:<org id>`, and approval events become workflow calls: a requested approval starts its `ApprovalWait` (so every approval now expires at its deadline), a decision signals it. A batch is marked relayed only after all of it was delivered; failures retry with backoff up to a minute (at least once, so consumers deduplicate on the event id).
  - Its own database role, `mos_relay` (migration 0023): reads every organization's events and can only set `relayed_at` once; no other table. `db-bootstrap --role relay` creates its login (`MOS_RELAY_DB_PASSWORD`, 24+ characters in hosted environments); `MOS_RELAY_DATABASE_URL` points the relay at it. ADR-019 addendum.
  - Verified: 6 tests on the database and Redis (role limits, id order, a failed delivery keeps the batch, two relays never share an event, stream content), 1 against the Temporal dev server (the relay starts the wait, a redelivery joins it, the relayed decision ends it, redeliveries after the end change nothing), 4 bootstrap tests. Full API suite: 973 passed.
  - Not yet: SSE from the streams to the browser, restarting task graphs after reviews, an ECS service for the relay and the workers (with the Temporal Cloud namespace, OD-09), a relay lag metric and alert, pruning relayed events.
- P2 PR "task graph" (stacked on the workflow fix): backlog 2.2.3 (acceptance: parallel ready tasks run) and 2.2.5 (acceptance: a runaway fixture halts and escalates).
  - `TaskGraph` workflow (`mos.orchestration.task_graph`): agent tasks run once their dependencies are approved, at most `max_parallel` at once (default 4); a failed, rejected or cancelled dependency cancels the chain below it with the reason.
  - Spend guard: agent spend on the instance's tasks past the limit (default USD 2, a placeholder until OD-03) blocks every agent task not yet started and the instance, with the reason, so a person decides; spend in another currency also halts. Tasks already running finish (they are paid for).
  - Verified: 5 tests (3 on the database: dependencies, cancellation chain, spend halt; 2 against the Temporal dev server: three ready tasks run two at a time, a graph with a 1-nano limit runs one task and blocks the rest). Run 3 times. Full API suite: 962 passed.
  - Not yet: restarting a graph after a person's review (needs review events in workflows, outbox relay), per-organization concurrency across graphs (Redis semaphores), a workflow runs page (2.2.6).
- P2 PR "approved decisions run" (stacked on policy rules): the workflow guard on `approved → scheduled/executing` accepted only `allow`, so an item whose action needed approval could never move on after a person approved it. It now also accepts `needs_approval` with an approved approval of the same payload, using the same rule as execution tokens. Verified: 1 new test (refused while waiting, moves once approved); workflow suite 24 passed.
- P2 PR "policy rules" (stacked on the approvals page): backlog 2.4.4 (acceptance: versioned rules, dry-run mode).
  - `mos.governance.policy`: typed rules with a scope (action types, departments, channels, brands), a condition (`cost_above`, `outside_hours` in a time zone, `contains_terms` that resists case, spacing, hyphens, look-alike and hidden characters, `number_above` at a payload path) and an effect (`deny` or `require_approval`). Conditions fail safe. `dry_run` rules are recorded on the decision (`action_request.policy_dry_run`, migration 0022) and change nothing.
  - `policy_set`: one current version per organization, saved as a whole with `PUT /orgs/{o}/governance/policies` (people with `governance.manage` and access to every brand; the same rules return the current version). Versions cannot be rewritten or deleted. The gateway evaluates the current set at step 5 for people and agents and records `v<n>`.
  - Verified: 17 tests (each condition, effects, scope, dry run, validation, versions and permissions, the gateway applying them, a person's request needing someone else's approval). Full API suite: 956 passed.
  - Not yet: a page to edit rules, MFA step-up on changes, routine rules for L4, rules on content facts (QA passed, approved claims) until content exists (P4).
- P2 PR "approvals page" (stacked on the approval wait): backlog 2.4.6 (acceptance: approve/reject with comment).
  - `/o/{o}/b/{b}/approvals` in the navigation for every member, with tabs Waiting, Approved, Rejected, Expired and Void. Each request shows the agent and version, why it waits, the time left, the estimated cost and the full content (text as written, anything else as JSON). Owners, admins and approvers see Approve (optional comment) and Reject (reason required); the API checks the permission again.
  - Verified: 6 unit tests for the helpers and messages, and a browser test against the real API and database that rejects one request with a reason and approves another. The e2e seeds the agent's request through the real gateway service (`apps/api/tests/e2e_seed_approval.py`), because agents do not submit actions through the product until publishing (P4/P5). Full e2e suite: 13 passed.
  - Not yet: the approvals bell in the top bar, and naming people who made or decided a request (the page says "A person").
- P2 PR "approval wait" (stacked on approvals): backlog 2.2.4, second part (signals and timers).
  - `ApprovalWait` workflow on the orchestration pool, id `approval:<approval id>`: reads the approval, then waits for the `approval_decided` signal, a recheck (default every 15 minutes, in case a signal was missed) or the deadline, at which it expires the approval as of the timer's time. Postgres holds the decision; the signal only says "read it now". The row lock means a person's decision and the expiry cannot both win.
  - Verified against the Temporal dev server: 3 tests (signal, missed signal caught by the recheck, deadline expiry with its audit event). Run 3 times: all passed.
  - Not yet: nothing sends the signal or starts the wait in production (done by the outbox relay, PR #52). Escalation before expiry needs notifications.
- P2 PR "approvals" (stacked on the eval gate): backlog 2.2.4, first part (acceptance: a changed payload voids the approval).
  - Every `needs_approval` decision opens one `approval` in the same transaction (migration 0021), bound to the request's payload hash, pending for 48 hours. The app role can change only its decision columns, so the binding cannot be rewritten.
  - A person with `approvals.decide` and access to the brand approves or rejects (a reason is required); agents never decide, and the person who asked for an action cannot approve it. `GET /orgs/{o}/brands/{b}/approvals?status=` (with the full content to approve) and `POST …/approvals/{id}/decision`.
  - Execution: `approvals.authorize` takes the hash of the content the caller holds now; different content is refused and voids an open or approved approval. Execution tokens are issued and redeemed for `needs_approval` requests only while their approval is approved, so a void between the two stops the token.
  - Verified: 6 tests. Not yet: the Temporal timer that expires approvals and signals the waiting workflow (next PR; until then overdue approvals show as expired and cannot be decided or executed), the approvals queue page (2.4.6), escalation.
- P2 PR "eval promotion gate" (stacked on agent evals): backlog 2.1.6 acceptance, a regression blocks agent version promotion.
  - `mos/agents/eval_results.json` records each evaluated version (fingerprint, eval set digest, score, previous version's score in the same run, route, date, cost). `python -m mos.cli agents-eval <agent> [--version n] --org --brand [--write]` runs the version and its predecessor with this environment's gateway.
  - The suite fails when an active version has no record for its exact definition, scores under 80%, or scores below its predecessor. Exempt: the three v1 agents, activated before evals existed, until a provider key allows a live run.
  - Verified: 4 more tests (the gate on the real registry, each refusal for a synthetic v2, baselines from another set refused, the command end to end on the fake model).
- P2 PR "agent evals" (stacked on the ledger fix): backlog 2.1.6, first part.
  - `mos.agents.evaluation`: eval sets per agent in `mos/agents/eval_sets/` (golden, edge and adversarial cases; inputs checked against every version's contract; at least 5 cases and one adversarial per active agent), deterministic grading (status, absent validation codes, checks on output paths), and a runner through the agent runtime; 80% of cases to pass.
  - Eval sets for the data analyst (6 cases), the Brand Guardian (6) and the CMO planner (5).
  - Verified: 8 tests; with stand-in models the runner scores a careful reviewer 6/6 and a pass-everything reviewer 3/6 (the deterministic checks catch banned terms and figures, the model must catch the rest). No live-model run yet: it needs a provider key.
- P2 PR "ledger commits on its own" (stacked on the chaos test): the gateway commits each attempt's `model_usage` row in its own transaction as soon as the provider answers (`Gateway(ledger=...)`, set by every worker), so spend is never lost when the caller's transaction does not commit, and quotas see it at once. Transcripts and the audit event stay with the caller. Found by the chaos test. Verified: 2 tests.
- P2 PR "chaos test" (stacked on the weekly review): P2 exit criterion 1, a workflow survives a worker killed mid-run without duplicate side effects.
  - Agent activities heartbeat while they run (model calls can take minutes), with a heartbeat timeout on the activity (60 s; `AgentTaskRequest.heartbeat_seconds`), so a killed worker is noticed in about a minute, not after the 30-minute limit. Crashed attempts retry after 5 s, doubling.
  - `tests/test_chaos.py` starts an agents worker as its own process, waits until it is inside the model call with the run's transaction open, kills it with SIGKILL, and lets a second worker finish: one execution, each task transition once, one ledger row, and the finishing attempt is the second. Run 3 times locally: 3 passes, about 17 s each.
- P2 PR "weekly review" (stacked on agent tasks): backlog 2.3.7 acceptance, an end-to-end workflow with the three first agents on the platform's own data.
  - `WeeklyReview` workflow (`mos.orchestration.weekly_review`): measurement calculates the period's KPIs in one realm; the data analyst and the CMO planner run in parallel as `AgentTask` children (planning is skipped, with a note, until the brand has objective weights); the Brand Guardian reviews the narrative with confirmed guidelines, approved claims and prohibited terms; the verdict is applied as the reviewing agent, never the author. People then review in `qa_review`.
  - Verified locally against the Temporal dev server on synced demo data: 4 tests (a banned word turns the guardian's pass into a revision; a clean narrative is approved; every step can run twice; an agent cannot review its own work).
- P2 PR "agent tasks" (stacked on the hybrid template): backlog 2.3.7, first part (agents run workflow tasks through Temporal).
  - `task.input` and `input_contract` (migration 0020); `agent_tasks.add_agent_task` pins the agent version and validates the input. Workflow inputs carry ids only (ADR-019 addendum).
  - `AgentTask` workflow on a new `agents` pool: claim (`assigned → in_progress`), then run with declared context and read-only tools; valid output → `qa_review`; escalation, quota, rejected request, input mismatch or a lasting outage → `blocked` with a reason; retries with doubling waits while the model is unavailable, blocking on the fifth attempt.
  - Verified locally: 7 tests (2 against the Temporal dev server). Not yet: the demo workflow that chains CMO planner, data analyst and Brand Guardian.
- P2 PR "hybrid template" (stacked on output validation): backlog 2.3.3, last template for P2 (`deterministic` comes with its first agent).
  - `mos.agents.hybrid`: deterministic checks per contract pair run before the model; findings are shown to the model, merged into its output (cannot be dropped; a pass becomes revise on a blocking or major finding) and stored in `agent_execution.checks` even when the model fails (migration 0019).
  - Brand Guardian: banned terms (any case, spacing, hyphens, look-alike or hidden characters) block; percentages and multipliers missing from approved claims block; prices missing from approved claims are major. Lexical only.
  - Verified locally: 12 tests. API suite 898 passed.
- P2 PR "output validation" (stacked on agent tools): backlog 2.3.4 (acceptance: uncited numbers flagged).
  - `mos.agents.validation`: per-contract deterministic checks after schema validation; `block` issues escalate with reason `validation_failed` (output kept for the reviewer), `flag` issues are recorded on a succeeded execution.
  - Numeric-claim guard for the data analyst: every number must be the value of a calculation the finding cites, or a plain year/month/day of a cited period; derived, rounded and zero-for-missing numbers are flagged; citing an unknown calculation blocks. Task graph and review consistency checks.
  - `agent_execution.validation` and reason `validation_failed` (migration 0018).
  - Verified locally: 11 tests. API suite 886 passed.
- P2 PR "agent tools" (stacked on agent context): handlers for the read-only tool catalogue.
  - `mos.agent_context.tools.catalogue(embedder)`: `facts.read`, `guidelines.read`, `claims.read`, `knowledge.search`, `kpis.read`, `measurement.explain`, each with a strict arguments model, one brand, row-level security and trust-labelled results.
  - New memory scope `company_documents`; `catalog.TOOL_SCOPES` maps each tool to the scope it reads, and a definition allowing a tool must declare that scope.
  - Verified locally: 8 tests (handlers and scope rule complete, scope rule enforced, facts/guidelines/claims, other brands and organizations see nothing, search labels by document trust, KPI definitions, measurement explain incl. missing and other-organization ids, a tool-loop agent reading claims end to end).
- P2 PR "agent context" (stacked on the tool loop): backlog 2.3.2 (acceptance: agents receive only declared scopes).
  - `mos.agent_context.build`: reads only the definition's declared scopes for one brand, labelled by trust: confirmed facts, proposed facts and guideline sections, confirmed guidelines, approved claims valid today, audience segments. Strategy, experiment and performance history have no source yet.
  - Runtime `context=`: items from undeclared or unknown scopes are refused before anything is called; items render inside `<context>` with trust labels, framing tags inside data are disarmed, and the audit event keeps per-scope counts and a hash. Runtime framing version 3.
  - New import layer `mos.agent_context` between the API/orchestration and the domain modules.
  - Verified locally: 7 tests (each scope and label, only declared scopes, one brand and one organization, brand-limited members, long items, rendering and tag disarming, the runtime's prompt and audit, refusal of undeclared scopes). 
  - Not yet: handlers for the catalogue tools, a context hash on the execution row.
- P2 PR "agent tool loop" (stacked on gateway tool use): backlog 2.3.3 (acceptance: a tool outside the whitelist is dropped and logged).
  - `llm_tool_loop`: up to 12 model calls; only tools both allowed by the definition and provided by the caller (`AgentTool`) are offered and run. Other calls get an error result and are logged (`agent.tool_refused` audit event, tool log, warning). Arguments validated first; handlers in a savepoint; results cut at 20,000 characters; one cost limit for all steps; `step_limit` escalation.
  - `agent_execution` gains steps, generation_ids and tool_calls (migration 0017, also allows reason `step_limit`). Runtime framing version 2.
  - Verified locally: 11 tests (loop, whitelist refusal with audit, invalid arguments, failing tool with a broken query, long results, step limit, cost across steps, structured agents never run tools, missing or misnamed tools, catalogue names, the fake gateway). API suite 860 passed.
  - Not yet: tool handlers for the catalogue (with the ContextBuilder, 2.3.2), the `hybrid` template.
- P2 PR "tool use in the model gateway" (stacked on agent executions): prerequisite for the `llm_tool_loop` template (2.3.3), ADR-018 addendum.
  - `ModelRequest.tools`, `Completion.tool_calls`, `Message.tool_calls` / `tool_results`, `Completion.as_message(provider)`. The gateway never runs a tool.
  - Claude API provider: tools sent with `tool_choice` left at auto; tool-calling turns replayed exactly (thinking blocks and signatures); results in one user message before any text; another provider's turn rebuilt from its calls. Fake provider calls the first tool once, then answers.
  - Tool-calling turns are not validated against the output model; final answers still are (and repaired). Transcripts record tool calls and results redacted (migration 0016). The spend limit's prompt bound counts tools and replayed turns.
  - Verified locally: 8 tests. API suite 849 passed.
- P2 PR "agent executions" (stacked on the per-call spend limit): backlog 2.3.3, first part (the `llm_structured` template).
  - `mos.agents.runtime.run(session, ctx, gateway, definition, payload, brand_id=, task_id=)`: input contract check, the definition's prompt with fixed runtime rules and the input as labelled data, structured output under the definition's per-execution cost limit.
  - `agent_execution` (migration 0015, RLS, append-only): agent and version, definition fingerprint, runtime version, contracts, input hash (the input itself is not stored), status and reason, escalation target, validated output, generation id, cost and limit, trace id. Audit event and outbox event `agent.execution_finished` per run.
  - Outcomes: succeeded; escalated (invalid output, refusal, cost limit); failed (model unavailable, retryable; request rejected); blocked (spend quota). Retired definitions never run, drafts only for evals, members limited to brands run only their brands.
  - Verified locally: 14 tests (provenance and prompt, cost cap, each outcome, input contract, runnable definitions, brand limits, task FK, isolation and append-only, every runnable definition on the fake gateway). API suite 841 passed.
  - Not yet: `llm_tool_loop` (tool whitelist, the 2.3.3 acceptance) and `hybrid` templates, the ContextBuilder (2.3.2), output validators and the numeric-claim guard (2.3.4), a Temporal activity and API for executions.
- P2 PR "per-call model spend limit" (stacked on agent definitions): prerequisite for agent executions (2.3.3), ADR-018 addendum.
  - `Gateway.generate(..., max_cost_nanos=...)`: before every attempt (fallbacks and repairs too) the gateway bounds the prompt's tokens from above and lowers `max_tokens` to what the remaining limit pays for at that route's price; when fewer than 256 output tokens fit, nothing more is called and the call ends `over_budget`. `ModelPrice.max_output` finds the most output tokens exactly (long-prompt rates included).
  - The prompt allowance (2,000 tokens for provider framing) is an estimate, so a recorded cost above the limit is reported (`Generation.over_limit`).
  - Verified locally: 13 tests (exact output fit, cap and prompt edges, long-prompt rates, prompt bound, unlimited calls unchanged, limit too small calls nothing, a repair it cannot afford is stopped, a repair gets only what is left, an outage costs nothing, a bound violation is reported).
- P2 PR "agent definitions and registry" (stacked on the business state machine): backlog 2.3.1 (acceptance: invalid YAML fails CI). ADR-020.
  - `mos.agents`: versioned definitions in `agents/definitions/<department>/<id>.v<version>.yaml`, typed Pydantic contracts by `<name>@<version>`, a read-only tool catalogue and memory scopes, and a lock file so published versions never change (`python -m mos.cli agents-lock`).
  - The loader rejects unknown fields, departments, contracts, scopes and tools, action patterns that match nothing, unknown escalation targets, unrouted task types and inexact cost limits.
  - First definitions: `cmo.planner@1` (task graph proposal), `d10.data_analyst@1` (narrative citing calculation ids, never computing numbers), `d5.brand_guardian@1` (review against guidelines and approved claims). All prohibit every action type.
  - Verified locally: 20 tests (real definitions load and are locked, contracts are valid structured-output schemas, current version selection, 15 invalid-definition cases, file naming and placement, changed or removed published versions).
  - Not yet: running agents (runtime templates, 2.3.3), output validation incl. the numeric-claim guard (2.3.4), the definition and execution tables, evals before promotion (2.1.6).
- P2 PR "business state machine and outbox" (stacked on Temporal workers): backlog 2.2.2 (acceptance: invalid transitions rejected).
  - `mos.workflow`: `workflow_instance`, `task`, `task_dependency` with the ORCHESTRATION_DESIGN §3 state machine as a pure, exhaustively tested function. Holds (blocked, paused) resume to the state they interrupted; archived, failed, rejected and cancelled are final.
  - Guards: the creator cannot approve their own work; human approval needs `approvals.decide`; nothing is scheduled or executed without an `allow` decision from the Action Gateway for the same brand; completion needs the platform's confirmation; holds and exits need a reason; a task's fourth revision is refused. Loop guards: at most 200 tasks and 6 levels per workflow, dependencies only on existing tasks of the same workflow (no cycles).
  - `mos.outbox`: `outbox_event` written in the same transaction as each change (with its audit event). Optimistic locking stops two writers moving the same item.
  - Migration 0014 (RLS on all four tables; events and dependencies append-only; workflows and tasks never deleted).
  - Verified locally: 23 tests (every state pair, holds, finals, graph limits, events written per step, nothing changes on a refused step, every guard, revision cap, concurrent writers, isolation and grants). API suite 791 passed.
  - Not yet: the outbox relay, a workflow API and UI (2.2.6), creating workflow instances from Temporal workflows, pausing items when a pause switch covers them.
- P2 PR "Temporal workers" (stacked on model transcripts): backlog 2.2.1 (acceptance: worker restart resumes). ADR-019.
  - `mos.orchestration`: client (Pydantic data converter; TLS required in staging and production), worker pools `orchestration` and `connectors` on their own task queues (`<prefix>-<pool>`), `python -m mos.cli worker --pool <pool>` with graceful shutdown, `make worker`.
  - First workflow `IntegrationSync`: one connector sync window, run by the connectors pool through the same service as the API. Rate limits retry after the platform's wait, outages retry with backoff, an expired sign-in or refused window fails at once after the account's new state is committed.
  - CI starts the Temporal dev server (image pinned by digest, also in docker-compose) and runs the new `temporal` tests.
  - Verified locally against Temporal server 1.32.3: 6 tests (error mapping, queue naming, TLS rule, sync across both pools with an idempotent repeat, a stopped worker's rate-limited sync finished by new workers, expired sign-in fails without retries and is recorded). API suite passed.
  - Not yet: ECS services for the workers (need the Temporal Cloud namespace and API key, OD-09), schedules (daily syncs), business state tables and the state machine (2.2.2), worker traces.
- P2 PR "model transcripts with redaction" (stacked on model spend quotas): backlog 2.1.5 (acceptance: PII fixtures redacted).
  - Every model attempt (outages, repairs and fallbacks included) stores its request and answer in `model_transcript`, linked one-to-one to its `model_usage` row. Texts are redacted first; the provider still receives the request as written.
  - `redaction.py` v1: secrets (API keys, bearer tokens, JWTs, AWS keys), email, UPI IDs, card numbers (Luhn), Aadhaar (Verhoeff), phone numbers (Indian and +country), PAN, IPv4. Counts per kind are stored with the version. Texts over 200,000 characters are cut and flagged. `MOS_MODEL_TRANSCRIPTS=false` turns storage off.
  - Migration 0013 (RLS, append-only, composite FK to the usage row of the same organization). ADR-018 addendum, SECURITY_AND_GOVERNANCE, DATABASE_SCHEMA.
  - Verified locally: 23 tests (15 PII fixtures redacted, 4 marketing texts unchanged including invalid card and Aadhaar checksums, counts, every attempt stored redacted with no raw PII anywhere in the row, off switch, truncation, isolation, append-only, cross-organization link refused). API suite 750 passed.
  - Not yet: names and street addresses (needs an entity recognizer, redaction v2), the 18-month retention job, a transcript viewer (with the workforce pages, 2.3.6).
- P2 PR "model spend quotas" (stacked on structured output): backlog 2.1.3 (acceptance: quota exceeded → typed error). Routing by task type already exists (#25).
  - Each organization has a daily and a monthly model spend limit in US cents: its newest `model_quota` row per period, or the platform default ($25 a day, $500 a month; `MOS_MODEL_DAILY_QUOTA_MINOR`, `MOS_MODEL_MONTHLY_QUOTA_MINOR`; placeholders until plan pricing, OD-03).
  - `Gateway.generate` raises `QuotaExceededError` (period, limit, spend, reset time) before calling any provider once spend since the UTC day or month start has reached a limit. Nothing is written for a refused call. 0 turns model calls off.
  - API: `GET /orgs/{o}/model-quotas` (everyone with `analytics.read`), `PUT /orgs/{o}/model-quotas/{day|month}` (owners via `budget.manage`, organization-wide members only, people only, audited with the previous limit). Migration 0012 (RLS, append-only). ADR-018 addendum, COST_MODEL, API_SPECIFICATION, DATABASE_SCHEMA.
  - Verified locally: 18 quota tests (UTC periods incl. year end, exact conversion, refusal after spend reaches the limit with no provider call or ledger row, zero limit, newest limit applies, earlier periods ignored, per-organization spend and limits, append-only, agents cannot change limits, API defaults, audit history, validation, every non-owner role refused, brand-limited owner refused). API suite 724 passed.
  - Not yet: reservations (quotas check spend, so calls already running can pass the limit by their own cost; budget ledger P7), a settings page in the web app, alerts before a limit is reached.
- P2 PR "structured output" (stacked on the model gateway): backlog 2.1.2 (structured output enforcement and repair loop; acceptance: invalid JSON never reaches the caller).
  - `Gateway.generate(..., output=SomeModel)` sends the model's JSON Schema to the provider (Claude API `output_config.format`) and validates every answer with Pydantic. An invalid answer is sent back once on the same route with the problems by field path; if it is still invalid the call ends as `invalid` with no answer. Refusals are not repaired; a repair outage starts over on the next route. ADR-018 addendum.
  - `model_usage` status `invalid` with error kind `schema_mismatch` (migration 0011; downgrade stops while invalid rows exist). Problems never include the offending values.
  - The fake provider answers with a schema-valid instance, so local and CI flows that need structured output work offline.
  - Verified locally: 9 structured-output tests (schema sent and transformed, fake instances for nested models and bounds, valid → parsed, repair succeeds, repair exhausted → invalid with nothing returned and no fallback, refusal not repaired, repair outage → next route). API suite 703 passed; mypy strict, ruff, import-linter, Semgrep project rules clean; alembic up/down/up and `alembic check` clean.
  - Not yet: streaming, per-task repair limits, eval harness (2.1.6).
- P2 PR "model gateway v1" (stacked on the analytics page): backlog 2.1.1 (provider interface, fallback) and 2.1.4 (cost ledger); P2 exit criterion 7 with one real provider.
  - `mos.model_gateway`: `Gateway.generate(task_type, system, messages)` tries the task type's routes in order (`routes.v1.yaml`) and falls back only when a provider is unavailable (5xx, 529, 429, 402, timeouts, connection, credentials, model not offered). Invalid requests and refusals stop the call; refusals are returned for a person to handle.
  - Providers: Claude API through the official `anthropic` SDK (Claude Opus 5.5, medium effort, automatic prompt caching, no sampling parameters) and a deterministic fake for local/CI (refused in staging and production).
  - `model_usage` ledger: one append-only, RLS row per attempt with tokens by kind and an exact `cost_nanos` from the versioned price table (`prices.v1.yaml`, Claude pricing page read 2026-12-13). One audit event per call. No prompt text stored. ADR-018.
  - Verified locally: 25 gateway tests (pricing page worked examples reproduced exactly, Haiku 5.5 long-prompt tier, SDK error mapping against a mocked transport, fallback, no fallback after a refusal or invalid request, ledger append-only and isolated). API suite 694 passed; pip-audit clean.
  - Not yet: Claude on Amazon Bedrock as the second route (needs AWS access and Bedrock pricing for ap-south-1), eval harness (2.1.6), the hosted secret for the API key (added when the first hosted worker calls the gateway).
- P2 PR "analytics page, MetricValue and inspector" (stacked on the integrations page): backlog 2.6.6.
  - `MetricValue` component renders all six classifications per UI_UX_DESIGN_SYSTEM.md §5 (unavailable is "—" with its reason, never 0; estimated, forecast and proxy carry a text chip) plus Provisional and Demo data badges. Values are formatted from exact decimal strings; money inputs from minor units without floats.
  - `/o/{org}/b/{brand}/analytics`: calculate any registry KPI for a period, realm (live or demo), optional channel and source. The result is stored and linked as `?calculation={id}`.
  - Inspector drawer (native dialog): definition and version, formula, limitations, summed inputs, every observation used with its source, the raw records with SHA-256, and the sources.
  - `GET /kpis` now also returns each KPI's input units and decimals.
  - Fixed: a new user's first page load sends several API calls at once, and they could fail on the users unique constraint (select-then-insert race). User creation now uses `ON CONFLICT DO NOTHING`; a regression test sends 6 concurrent first requests.
  - Verified locally: 40 web unit tests (every classification rendered); 12 Playwright e2e tests, including sync → demo CTR → inspector shows formula, inputs, 60 observations and the raw hash → the same KPI on live data is unavailable. API suite 666 passed.
  - Not yet: trend charts, saved views and the dashboard metrics endpoint (`GET /brands/{b}/metrics`), freshness dot (2.6.7).
- P2 PR "integrations page" (stacked on connector sync): web half of backlog 2.5.2 (badge shown) and the account half of 2.5.3 without OAuth.
  - `/o/{org}/b/{brand}/integrations`: connected accounts with status and a "Demo data" badge for simulated accounts; connect, reconnect, disconnect (each through the Action Gateway, with its reasons shown when refused) and sync a date window. Expired sign-ins show as `expired` with the platform's message.
  - Available platforms list; real platforms show "Sign-in not built yet" and cannot be connected.
  - OpenAPI now documents the 200 replay bodies (connect, sync, measurement upload, pause), so the generated client types them.
  - Verified locally: 33 web unit tests; 11 Playwright e2e tests, including connect → sync 300 demo numbers → replay → expired sign-in → disconnect → reconnect.
- P2 PR "connector sync into measurement" (stacked on integration accounts): backlog 2.6.1 for connector sources (P2 exit criteria 4 and 6 with simulated data).
  - `POST …/integrations/{id}/sync` pulls a window from a connected account into its measurement source; replaying the same window and payload returns the earlier run.
  - Raw payload kept write-once with SHA-256; drafts validated against the KPI registry and the window; unchanged values skipped, changed values supersede (re-syncs never double count).
  - Platform errors: rate limits block the account in the shared limiter (429), expired credentials mark the account `expired` (409) so the gateway sees it, transient 503, permanent 422, invalid connector output stores nothing (502).
  - Verified end to end: connect a simulated account → sync → CTR calculated in the demo realm → explain shows the run whose raw hash matches the stored object; the live realm stays `unavailable`.
  - Not yet: scheduled syncs (Temporal, 2.2.x), freshness alerts (2.6.7).
- P2 PR "integration accounts and the connector worker" (stacked on execution tokens): backlog 2.5.2 (simulated accounts) and the account half of 2.5.3, without OAuth.
  - `integration_account` (no credentials; revoked, never deleted). Connect and revoke are always-human gateway actions with tokens and recorded outcomes; refusals are kept and reported (`action_not_allowed` with reasons).
  - Connecting creates the account's measurement source (`data_source.connector`, demo realm for simulated), which refuses manual uploads; revoking marks it revoked, reconnecting reactivates it.
  - The gateway integration port now reads real account state (connected, scope missing, token expired, not connected).
  - Connector worker (`execute_allowed`): the only caller of `execute`; account and rate limit checked before the token is spent; every outcome recorded; unexpected errors after sending become `unknown`; platform rate limits block the account in Redis.
  - API: connectors catalogue, list/connect/revoke integrations. Real platforms answer `oauth_required` until 2.5.3.
  - Verified locally: 657 API tests (20 new: gateway flow and refusal kept under pause, revoke/reconnect, permissions, cross-org and cross-brand isolation, port states, worker success/failure/unknown/rate limits, token left usable when refused before redeeming); migration up/down/up and `alembic check` clean.
- P2 PR "execution tokens" (stacked on the connector SDK): completes gateway step 8 (SECURITY_AND_GOVERNANCE.md §3) from backlog 2.4.1.
  - On `allow`, a signed token (HMAC-SHA256 over organization, action request, payload hash and expiry; 5 minutes) is issued. Redeeming checks signature, expiry, decision and pauses again, then inserts `action_execution`; its unique request id makes every token single-use.
  - Only redemption builds an `ApprovedAction`, enforced by a new Semgrep rule; connectors accept nothing else.
  - The platform's answer is stored write-once with its SHA-256; an action counts as done only when it succeeded and was verified. Unknown outcomes are recorded as `unknown` for reconciliation.
  - `MOS_EXECUTION_TOKEN_SECRET` is required (32+ characters) in staging and production; Terraform generates it into Secrets Manager.
  - Fix to the staging Terraform from the infrastructure PR: the migrate task now gets the same settings as the API (it would have failed hosted settings validation).
  - Verified locally: 637 API tests (14 new, including 3 tenant-isolation cases for `action_execution`: single use, forged/tampered/expired/other-org tokens, pause after decision, simulated publish recorded and verified, unverified/failed/unknown outcomes, no deletes, hosted secret rules); Semgrep rule examples pass; `terraform validate` passes.
- P2 PR "connector SDK and simulated connector" (stacked on the Action Gateway): backlog 2.5.1 (contract, rate limiter, conformance kit) and the connector half of 2.5.2.
  - Connector contract v1 (`mos/connectors/sdk.py`): capability profile, health, sync with the raw payload kept, execute only an `ApprovedAction`, verify execution; typed errors (rate limited with retry-after, transient, auth expired, permanent). No credentials in the contract.
  - Shared Redis token buckets per platform and account, using Redis time and atomic Lua; Retry-After blocks an account and is never shortened.
  - Conformance kit (`tests/connector_conformance.py`): profile metrics must be KPI registry inputs, actions must be gateway catalogue types, real connectors must cite official docs with a date; sync observations within the window with money in minor units and missing never 0; execute idempotent and verified.
  - `simulated_social`: demo realm only; deterministic daily metrics (INR) parsed from the raw payload, about 1 day in 30 withheld; idempotent execute with verification; failure injection for tests and demos.
  - ADR-017: connectors live in `mos.connectors` inside the API package (CLAUDE.md layout updated).
  - Not yet: integration accounts, connect/revoke through the gateway, execution tokens, syncing into measurement and the demo badge (next PR); OAuth and webhook inbox (with the first platform connector).
  - Verified locally: 623 API tests (13 new, including rate limiter concurrency against Redis).
- P2 PR "Action Gateway v1" (stacked on the measurement store): backlog 2.4.1, the pause part of 2.4.2 (API, no UI yet) and autonomy resolution from 2.4.3; P2 exit criterion 3 (deny when paused, over budget, or autonomy insufficient).
  - Action type catalogue in code (`mos/governance/catalog.py`), matching AUTONOMY_POLICY.md §3 plus integration connect/revoke; each type lists its departments, the permission a person needs, and whether it is public-facing, financial, spending, always-human or never routine.
  - Pure decision function: pause → catalogue → integration → authority → autonomy (agents only) → policy → budget. First deny wins; approvals collect into `needs_approval`.
  - Fail-safe defaults until later modules exist: nothing is routine (L4 acts like L3), spending actions are denied for everyone (no budget ledger), no integration is connected and no agent is delegated anything.
  - Pauses at org, brand, department, channel and campaign scope through the API (`governance.manage`), read from the database on every decision; operator global pause via `mos pause-global` on a table the app can only read.
  - Autonomy settings are versioned rows; resolution: most specific wins, lowest enclosing level wins for public-facing and financial actions, default L1.
  - Every decision is stored append-only in `action_request` with its reasons and an audit event; idempotency keys replay the first decision and refuse changed content.
  - New permissions: `actions.execute` and `ads.manage` (owner, admin, marketer), `integrations.manage` (owner, admin).
  - Not yet: execution tokens (with the connector SDK, 2.5.1), approvals (2.2.4), policy rules (2.4.4), the autonomy write API with MFA step-up (2.4.3, 1.2.8), pause and approvals UI, budget reservations (E7.1).
  - Verified locally: 610 API tests (274 new: 240 decision-matrix and property tests, 25 API/service tests, 9 tenant-isolation cases for the new tables); migration up/down/up and `alembic check` clean.
- P2 PR "measurement store" (stacked on KPI registry v1): backlog 2.6.1, 2.6.2 and 2.6.4 (calculation records and `explain`); P2 exit criterion 6 (demo never in live), and the "value → raw payload" half of criterion 4 for uploaded data.
  - Tables `data_source`, `sync_run`, `metric_observation`, `metric_calculation` with RLS. Observations and calculations are append-only (the app role cannot UPDATE or DELETE); a correction is a new row that `supersedes` the old one, once, from the same source, for the same metric and period.
  - Upload API for manual and simulated sources: one idempotency key per run (a retry replays the first run), validation against registry metric keys and units (money in whole minor units with a currency, counts whole, missing never stored as 0), raw request body written once to object storage (`If-None-Match: *`) with its SHA-256.
  - Demo isolation in three places: simulated sources are always `demo` (DB check), each observation's realm must equal its source's realm (composite FK), and calculations read one realm only.
  - Calculations combine inputs from different sources per channel and period (ad spend + analytics revenue), refuse double counting when two sources report the same metric (choose a source), flag mixed currencies, and mark recent periods `provisional` using the source's settlement days. Every calculation is stored with the KPI version and the observation ids it used; `explain` returns formula → observations → runs (raw hash) → sources.
  - New permission `data.manage` (owner, admin, analyst) for sources and uploads; anyone with `analytics.read` can calculate.
  - Not yet: connector sources (GA4, Search Console, Meta: need app approvals and the connector SDK), FX conversion, monthly partitions (deferred, see DATABASE_SCHEMA.md §3), freshness alerts (2.6.7), the MetricValue UI (2.6.6).
  - Verified locally: 336 API tests (38 new: 26 measurement API tests covering isolation, demo vs live, append-only grants and replay, plus the tenant-isolation suite over the 4 new tables), migration up/down/up and `alembic check` clean.
- P2 PR "KPI registry v1" (stacked on staging infrastructure): backlog 2.6.3; P2 exit criterion 5.
  - 35 versioned KPI definitions (`mos/measurement/kpis/*.v1.yaml`) covering KPI_REGISTRY.md §2 and every KPI objectives can target; a lock file makes published versions immutable.
  - Restricted formula language (allow-listed AST, Decimal) with money/number unit checks at load time.
  - Calculation engine: ratio of sums, missing and zero denominators give `unavailable` with a reason, integer minor units with currency exponents, mixed currencies refused, required context (ROAS attribution model and window), reach never summed across periods and labelled `proxy` across platforms, per-channel-only KPIs refused across channels. Output is the `MetricValue` envelope.
  - Objectives now validate KPI keys against the registry; `GET /kpis` returns version, category, formula and classification.
  - Verified locally: 298 API tests (78 new, including hypothesis properties for ratio of sums and missing ≠ zero).
- P1 PR "staging infrastructure and deploy pipeline" (stacked on observability): backlog 1.1.4, and image CVE gating for deploys (1.1.3).
  - `infra/terraform/bootstrap` (state bucket, GitHub OIDC deploy role) and `infra/terraform/staging` (VPC, RDS Postgres 16, Redis, uploads bucket, ECR, ECS Fargate web/api/clamav with Service Connect, ALB for the web app only, Secrets Manager, KMS, logs). Setup steps in `infra/terraform/README.md`.
  - `.github/workflows/deploy-staging.yml`: on merge to main, build and push images, stop on critical ECR scan findings, run migrations as a one-off task, roll out API then web, smoke test. Inactive until the `staging` environment has `AWS_DEPLOY_ROLE_ARN`.
  - Hosted settings: S3 is reached with the task role (no MinIO defaults); `db-bootstrap` runs in hosted environments only with a 24+ character password from the secret store.
  - CI: Terraform format/validate job; Semgrep adds `p/terraform`.
  - Verified locally: `terraform validate` passes for both stacks (Terraform 1.17.3, AWS provider 6.75.0); 220 API tests. Not applied: needs the AWS account, domain/certificate and login provider (blocker for P1 exit criterion 6).
- P1 PR "observability baseline" (stacked on images/SAST): backlog 1.1.5.
  - OpenTelemetry tracing: request span per route plus a span per SQL statement in the same trace (AC "trace spans API→DB visible"); OTLP/HTTP export when `MOS_OTEL_EXPORTER_OTLP_ENDPOINT` is set.
  - JSON logs with trace, span, request and organization ids; one access line per request; uvicorn logs go through the same handler.
  - `X-Request-ID` on every response; unhandled errors return problem+json `internal_error` with trace and request ids and never the exception text.
  - Privacy: no query strings, bound SQL values, bodies, headers or emails in spans.
  - Verified locally: 218 API tests (6 new); a real uvicorn run exported spans to a local OTLP sink and wrote JSON logs with ids.
- P1 PR "container images and SAST" (stacked on the claims/products/audiences pages): backlog 1.1.3 (SAST, build images).
  - `apps/api/Dockerfile` (uv, production deps only, non-root uid 10001, migrations included, `alembic upgrade head` as a one-off) and `apps/web/Dockerfile` (Next.js standalone server, non-root). Both read all settings at runtime, so one image serves every environment.
  - CI job builds both images, checks they run as non-root, runs migrations and role bootstrap from the API image, then starts both containers and checks readiness, security headers (including the runtime upload origin) and static assets.
  - Semgrep CI job: security packs (python, typescript, react, dockerfile) plus project rules in `tools/semgrep/mos.yaml` for CLAUDE.md constraints (no SQL string building, no shell, money never float, JWT always verified, no browser storage, no raw HTML). Rules have examples tested with `semgrep --test`.
  - `db-bootstrap` now lets Postgres quote the role name and password (`format %I/%L` from bound settings) instead of splicing them into SQL; RLS migration helpers validate identifiers.
  - Not yet: image CVE scanning (see TESTING_STRATEGY.md; Trivy's action was compromised in March 2026, CVE-2026-33634).
  - Verified locally: production-only install runs migrations to head and serves /healthz and /readyz; the standalone web server serves pages, assets and headers; 7/7 Semgrep rule examples pass and the repo has 0 findings for project rules. Docker is not available locally, so the image builds are verified in CI.
- P1 PR "claims, products and audiences pages" (stacked on the knowledge pages): completes backlog 1.4.6.
  - Approved claims: draft → send for approval → approve/reject with a note → retire; rejected claims can be edited and resent. Approval without evidence or an explicit "no evidence" tick is refused by the API and explained in the page.
  - Products: add one, or import a CSV (any bad line rejects the whole file and the page lists each line's problem); archive and restore. Money is parsed from text to integer minor units without floats (`lib/money.ts` mirrors `mos.core.money`) and shown with Indian digit grouping; gross margin shows "unavailable: unit cost missing" instead of a number when cost is unknown.
  - Audiences: structured fields limited to the API's allowed attributes; sensitive attributes are refused with the matched words shown.
  - Verified locally: 27 web unit tests; 10 Playwright e2e tests.
- P1 PR "knowledge pages" (stacked on the objectives/company/guideline pages): backlog 1.4.6 (part), UI for 1.5.1-1.5.5.
  - Documents: list with pipeline status, scan result ("not scanned (local)" is shown, never implied clean) and passage count; upload goes from the browser straight to object storage with the API's presigned POST, then the API verifies, scans and indexes it while the page polls. Download is a short-lived signed link.
  - Facts: confirm (new version each time), accept or reject proposals, retract. Search: hybrid, keyword or semantic, and the page says when the local lexical embedder is in use.
  - Security headers now come from `proxy.ts` per request; `connect-src` admits only `MOS_UPLOAD_ORIGIN` (validated as a bare origin) for uploads.
  - Verified locally: 20 web unit tests; 7 Playwright e2e tests, including upload → ready → search → download and a fake PDF refused as `rejected`. e2e uses moto's S3 server as object storage.
- P1 PR "objectives, company and guideline pages" (stacked on the web shell): backlog 1.4.6 (part), 1.6.4 (WeightAllocator UI).
  - Objectives: list with completeness badges, create form, per-objective KPI target editor (baseline or reason, floor, currency, primary), WeightAllocator with live normalized preview (same largest-remainder rounding as the API) and versioned save.
  - Company profile form with version list, compare-with-current diff and restore. Brand guidelines: 17 sections, confirm a section, accept or reject AI proposals.
  - Forms keep what the person typed when a save fails.
  - Verified locally: 17 web unit tests; 5 Playwright e2e tests, including the 280% reference mock saved through the UI as 1.8/1.8/35.7/35.7/25.0 and profile versioning (save, compare, restore).
- P1 PR "web app shell" (stacked on knowledge part 2): backlog 1.3.1 (shell), 1.3.2 (design tokens and base components), 1.3.4 (generated API client), part of 1.4.6.
  - Sign-in with any OIDC provider (authorization code + PKCE, state and nonce) so OD-06 does not block; a local/CI-only developer sign-in that signs tokens with the shared dev secret. Access tokens stay server-side in an encrypted httpOnly cookie; the browser never holds them.
  - Typed API client generated from the API's OpenAPI document; CI fails when it is stale.
  - Org list and create, brand shell with navigation limited to working pages (Home, Team, Audit log), setup checklist on Home, team list, audit log with chain verification. Security headers (CSP, frame-ancestors none).
  - Verified locally: 14 web unit tests; Playwright e2e against the real API and Postgres onboards two organizations through the UI and proves a cross-organization URL returns 404. A new CI job runs the same e2e.
- P1 PR "knowledge base part 2" (stacked on part 1): backlog 1.5.2-1.5.4. Completes E1.5.
  - Ingest continues after verification: text extraction (PDF per page, DOCX, HTML without scripts/styles, Markdown, text) in a sandboxed child process (ADR-015), deterministic chunking (about 1,000 characters, 150 overlap, Hindi danda aware), embeddings, then `ready`. No text gives `unparseable` (original kept); an embedding outage gives `failed` and `/complete` retries.
  - Embeddings: Cohere Embed Multilingual v3 on Bedrock in ap-south-1 (ADR-016, Proposed; needs model access enabled in the AWS account). Local/CI use a lexical hashing embedder, refused in staging/production.
  - Search: `GET /knowledge/search`, keyword (Postgres full-text, `simple` config) + semantic (pgvector cosine, same model only) fused by reciprocal rank; brand-scoped and RLS-limited. Results carry document, page range, trust level and which method matched.
  - Verified locally: 200 tests pass. Cross-organization and cross-brand searches return nothing; the isolation suite covers the new chunk table.
  - Known limitations: no OCR for scanned PDFs; HNSW search with tenant filters can under-return on large shared tables until pgvector iterative scans (0.8+) are enabled in staging.
- P1 PR "knowledge base part 1" (stacked on the objectives PR): backlog 1.5.1 (secure upload) and 1.5.5 (verified facts).
  - Verified business facts: versioned; proposals (people or, later, agents) never count until someone with `facts.confirm` accepts them; confirmer and time stored; retract keeps history.
  - Upload: presigned POST pinned to one key, content type and size range; the API then re-checks size, detects the real type from the bytes (PDF, DOCX, HTML, Markdown, text), blocks zip bombs and path traversal in DOCX, hashes, dedupes per brand and malware-scans with clamd. Failed files are deleted from storage; a scanner outage fails closed (`failed`, retryable). HTML is only ever served as a plain-text attachment.
  - Scanner is `disabled` only in local/CI (documents then show `not_scanned`, never `clean`); staging/production refuse to start without clamd.
  - Verification runs after the response as a FastAPI background task; it moves to a Temporal activity in P2. Known limitation until then: a restart during verification leaves the document in `verifying`.
  - Verified locally: 176 tests pass (fake S3 via moto; a protocol-level fake clamd); the real-clamd test is skipped locally. A new CI job runs the scanner against a real clamav/clamav container with the EICAR test file.
- P1 PR "objectives and weights" (stacked on the business-intelligence PR): backlog 1.6.1-1.6.4 (API only; the weight-allocator UI ships with the web app shell).
  - Objectives per brand (category, priority, timeframe, typed operating constraints, status).
  - KPI targets against a versioned KPI key list (27 v1 keys with unit and direction). A baseline is required, or an explicit reason it is unavailable (missing is not zero). Targets must improve on the baseline in the KPI's direction; a floor must sit between baseline and target; money KPIs need an ISO currency. One primary KPI per objective.
  - Completeness check lists what an objective still lacks (`kpi_target`, `primary_kpi`, `baseline`, `operating_constraints`).
  - Objective weights: sliders store raw importance 0-100; every save is a new immutable version, normalized to fractions that sum to exactly 1 (8 dp, rounding residue on the largest weight). Display percentages use largest-remainder rounding, so they always total 100.0. The 280% reference mock gives 1.8 / 1.8 / 35.7 / 35.7 / 25.0, covered by a test. Weights must cover exactly the active objectives.
  - Validation errors no longer echo the submitted input back in the problem+json body.
  - Verified locally: 129 tests pass (incl. a property-based test for normalization); the isolation suite picks up the 4 new tables automatically.
- P1 PR "business intelligence" (stacked on the auth PR): backlog 1.4.1-1.4.5.
  - Versioned company profile (history, diff, restore; identical saves do not create versions).
  - 17 brand-guideline sections: confirmed vs AI-proposed; only a person can confirm or accept a proposal.
  - Approved claims lifecycle (draft → pending → approved/rejected → retired); approval needs evidence or an explicit "no evidence" acknowledgement, enforced in the service and by a DB check constraint.
  - Products (integer minor units; deterministic gross margin, `unavailable` when inputs are missing), all-or-nothing CSV import, markets, competitors.
  - Audience segments with an allow-list of attributes and a keyword guard for sensitive categories (health, religion, ethnicity, sexual orientation, political/union, genetic/biometric, criminal, financial vulnerability). Known limitation: keyword-based, not a classifier.
  - Verified locally: 106 tests pass; isolation suite now covers 11 tenant tables; composite brand FK proven to reject cross-org brand references below the API.
- P1 PR "authentication, roles and organization API" (stacked on the tenancy PR): backlog 1.2.1, 1.2.4.
  - Provider-agnostic OIDC bearer-token verification (issuer, audience, JWKS); a local-only HS256 dev mode that refuses to start in staging/production.
  - `/api/v1/me`, org create/read/update, brands, members (role/brand scope/revoke), audit list + chain verification. Errors are problem+json.
  - Non-members get 404 for another org's resources. Owner rules: only owners grant/change owner access; the last owner cannot be removed.
  - Verified locally: 58 tests pass (26 new HTTP tests: token rejection cases, cross-tenant 404s, full role matrix, owner rules, brand scoping, audit paging).
- P1 PR "database, tenancy and audit" (stacked on the foundation PR): backlog 1.2.2, 1.2.3, 1.2.6, 1.2.7.
  - Postgres RLS with forced policies, two DB roles, composite brand FK helper, hash-chained audit log with advisory-lock ordering.
  - Isolation suite discovers every tenant table from ORM metadata and fails if one lacks forced RLS and a policy.
  - Verified locally against Postgres 16 + pgvector and Redis: 32 tests pass (incl. migration upgrade → downgrade → upgrade).
- P1 PR "repository foundation": backlog 1.1.1 (monorepo scaffold), 1.1.2 (compose dev stack), 1.1.3 (CI, partial), 1.1.6 (module boundary lint).
  - Verified locally: ruff, ruff format, mypy --strict, import-linter, 4 unit tests, web lint/typecheck/build, pip-audit and pnpm audit clean.
  - Integration tests (readiness, pgvector, Redis) pass in CI against Postgres+pgvector and Redis service containers. The full compose stack has not been started anywhere yet (no Docker in the build environment).
  - Still to do for 1.1.3: SAST (Semgrep), container image build and scan. 1.1.4 (staging IaC), 1.1.5 (observability) come next.
- Decisions recorded 2026-12-12: OD-01, OD-05, OD-09, OD-10, OD-15 decided. OD-06 (login provider) awaiting choice.
- Aertrip review of Phase 0 documents and the open decisions below.

## Outstanding
- P1 still to build: invitations (1.2.5), admin/export/delete (1.7.x), applying the staging stack (needs AWS access, domain, login provider).
- P0-05 register developer apps and start business verification with Meta, Google (Ads developer token, OAuth consent), LinkedIn and X. These reviews are the longest external lead time.
- Each ADR moves from Proposed to Accepted after review.

## Blockers
- OD-06 login provider: both apps work with any OIDC provider; staging needs the chosen provider's issuer and client id.
- Staging deploy (P1 exit criterion 6): needs an AWS account decision (separate account recommended), region confirmation (ap-south-1), a staging host name with an ACM certificate, and someone with admin access to apply `infra/terraform/bootstrap` once. Steps in `infra/terraform/README.md`.

## Known issues / limitations of this draft
- Integration rows are from public docs as of Dec 2026 and must be re-validated per connector (INTEGRATION_MATRIX.md §7).
- Effort estimates assume ~4 engineers + 1 designer; no calendar dates assigned (per PRD).
- Cost model has structure only; unit prices are to be measured in P2.
- Nothing is deployed. All verification so far is local and CI.
- A model call cut off by a killed worker before the provider answered is not in `model_usage` (the row is written when the answer arrives). Providers may still bill tokens generated before the cut.

## Open decisions
| ID | Decision | Why it matters | Proposed default |
|---|---|---|---|
| ✅OD-01 | First tenant | — | **Decided 2026-12-12**: the product is a separate SaaS, independent of Aertrip. Aertrip is customer #1 (design-partner tenant) and has no special code paths. |
| OD-02 | Agency / white-label operation needed early? | Cross-org membership model | Later (P9); data model already allows it |
| OD-03 | Business model and pricing (seats, brands, AI credits) | Billing design, per-org AI caps | Tiered + metered AI credits |
| OD-04 | Paid data providers for research/SEO/social listening (e.g. DataForSEO, Semrush, Ahrefs, Brandwatch) | Research quality vs cost; PRD forbids scraping against terms | Decide in P3 with budget |
| ✅OD-05 | Launch markets and first-wave channels | — | **Decided 2026-12-12**: India first, most prominent channels first. Proposed order: Instagram, YouTube, Facebook, LinkedIn, X; TikTok excluded (unavailable in India). Languages: English + Hindi first. See OD-15 for WhatsApp. |
| ★OD-06 | Identity provider | P1 auth | Recommended: WorkOS AuthKit (free to 1M MAU incl. MFA; enterprise SSO billed only per connection when a customer needs it). Alternatives: Clerk, Auth0, Keycloak (self-hosted) |
| OD-07 | Data residency / hosting region | DPDP / GDPR exposure | Single region close to first tenant; cells in P9 |
| OD-08 | Allowed AI providers and data-retention terms per tenant | Gateway config, contracts | Multi-provider; zero-retention enterprise terms where available |
| ✅OD-09 | Cloud provider | — | **Decided 2026-12-12**: AWS, using Aertrip's existing servers/account; Temporal Cloud now, self-host later. Recommendation: run the SaaS in its own AWS account (or at least its own VPC, IAM boundary and KMS keys) under Aertrip's AWS Organization, so customer data and blast radius stay separate from Aertrip's production systems and the product can be spun out later. Confirm region (ap-south-1 Mumbai proposed). |
| ✅OD-10 | Team and working model | — | **Decided 2026-12-12**: AI writes the code; one human (the founder) reviews and merges. CI is treated as the second reviewer. |
| OD-11 | Default definitions: qualified lead, CAC cost scope, attribution window | KPI defaults | Configurable per org; defaults documented in KPI registry |
| OD-12 | Email service provider | P6 | Decide in P5 |
| OD-13 | Legal counsel for privacy, AI-content labelling, ad disclosure in launch markets | Policy rules | Needed before P5 |
| ✅OD-15 | WhatsApp Business as a channel | — | **Decided 2026-12-12: yes.** Added to wave B (see INTEGRATION_MATRIX.md, AUTONOMY_POLICY.md). |
| OD-14 | Figma design library wanted, or code-first design system only? | Design workflow | Code-first (Storybook); Figma optional |

## Interpretations awaiting confirmation
See PRODUCT_REQUIREMENTS.md §6: Company=Organization with Brands under it; agents as logical roles in workflows; Level 5 cannot change governance; Reddit/Snapchat organic start in assisted mode; objective sliders store raw importance and always save normalized weights (the 280% mock normalizes to 1.8 / 1.8 / 35.7 / 35.7 / 25.0%).
