# Orchestration Design

Status: Phase 0 draft v0.1. Diagrams: `diagrams/04-marketing-workflow.md`, `05-approval-governance.md`.

## 1. Engine choice
Temporal (self-hosted or Temporal Cloud, OD-09) for durable execution, timers, signals (approvals), retries, and history. Alternatives considered: Celery + DB state machine (rejected: hand-rolled durability), Prefect/Dagster (data-pipeline oriented), Inngest/Restate (viable, smaller ecosystem). ADR-003.

Workflow code is deterministic; all IO (LLM, DB writes with side effects, connectors) is in activities.

Built so far (P2, ADR-019): `mos.orchestration` with worker pools `orchestration` and `connectors`, the Pydantic data converter, and `IntegrationSync` (one connector sync window as a durable workflow; rate limits retried after the platform's wait, outages with backoff, final errors fail at once). A stopped worker's workflow is finished by the next worker (tested against the Temporal dev server in CI). Agent tasks (backlog 2.3.7, ADR-019 addendum): a third pool, `agents`, and the `AgentTask` workflow, which runs the pinned agent of one task with the task's stored input, its declared context and the read-only tools; a valid output moves the task to `qa_review`, an escalation, spend quota, rejected request or lasting outage moves it to `blocked` with the reason, and held, cancelled or finished tasks are left alone. Workflow inputs carry ids only. The first workflow where agents work together is `WeeklyReview` (backlog 2.3.7): for one brand, period and data realm it opens a `weekly_review` instance, has measurement calculate the KPIs (the request's, else those the brand's objectives target, else impressions, engagement rate and engaged sessions), runs the data analyst on them and the CMO planner on the weighted objectives as parallel `AgentTask` children, gives the analyst's narrative to the Brand Guardian with the confirmed guidelines, approved claims and prohibited terms, and applies the verdict as the reviewing agent (pass approves, revise asks for a revision, reject rejects; an agent can never review its own work). The guardian's review and the plan stay in `qa_review` for people, and so does the instance. Each step is idempotent (the instance is keyed by its Temporal run, tasks by key).

## 2. Domain state vs engine state
Temporal holds execution state; Postgres holds **business state** (`workflow_instance`, `task`, `task_dependency`) so the UI, audit and reporting never query Temporal directly. Every state transition is written by an activity in the same transaction as an outbox event.

Outbox relay (built in P2): `python -m mos.cli outbox-relay` (`mos.orchestration.relay`, one process per environment; more can run). It logs in as a member of `mos_relay`, which can read every organization's events and only mark them relayed. Each batch (oldest id first, rows locked with SKIP LOCKED) is appended to the organizations' Redis streams and turned into workflow calls, then marked in the same transaction; a failure leaves the batch pending and it is retried with backoff (at least once). Workflow calls so far: `governance.approval.requested` starts `ApprovalWait` (an existing run is joined, a finished one left alone) and `governance.approval.decided` signals it; `integration.connected` starts the account's `AccountSync` or signals the running one (signal-with-start), and `integration.revoked` / `integration.expired` signal it; `data_export.requested` starts `DataExport` (id `data-export:<export id>`, orchestration pool; a build activity with heartbeats, 3 attempts, then the export is marked failed with a safe reason; P1 1.7.2). `org.deletion_scheduled` starts `OrgDeletion` (id `org-deletion:<deletion id>`, orchestration pool), which waits on a durable timer until the purge date, rereads the deletion at least daily and on the `deletion_changed` signal (`org.deletion_cancelled` sends it), and then runs the purge activity (heartbeats, up to 10 attempts over hours; a missing grant fails it at once for an operator). The activity checks again under a row lock that the deletion is due and not cancelled before deleting anything, and deletes the organization's Redis event stream afterwards. A missing run is ignored because Postgres holds the state. Every handler must be idempotent.

Sign-in release (built in P2): `SignInRelease` (id `sign-in-release:<credential id>`, orchestration pool; the relay starts it on `integration.sign_in_released`) runs one activity in the connectors pool, the only pool that can open sign-ins: revoke the grant at the provider unless another sign-in of the same person uses it, then delete the sign-in. While the provider is unavailable it retries (30 s doubling to 15 min, 8 attempts, about an hour), then deletes the sign-in without revoking.

Scheduled syncs (built in P2, 2.6.7): `AccountSync` (id `account-sync:<account id>`, orchestration pool) runs for each connected account. Every interval (the connector's `sync_interval_hours`, 6 by default) it syncs each resource over the latest complete days, reaching back over the source's settlement window (yesterday and the day before at least; a connector's `settlement_days` sets it, 3 for GA4), as `IntegrationSync` children, whose sync activity runs on the connectors pool, the only workers that can open stored sign-ins; a sync still retrying is not started again and the round does not wait past the interval for it (children are abandoned, not cancelled, when a run ends). It then reviews the source's freshness: `measurement.source.stale` once when the source passes its SLA (or, never synced, its SLA since creation) and `measurement.source.resolved` once when it syncs again or is deactivated, each with an audit event. An expired account is reviewed but not synced, so the alert says it needs reconnecting. A revoked account ends the run; the run continues as new every 100 rounds. The `account_changed` signal starts the next round at once.

## 3. Workflow states (business)
Main path: `draft → planned → assigned → in_progress → qa_review → (revision_required ↺ in_progress) → approved → scheduled → executing → completed → measuring → optimizing → archived`
Side states: `awaiting_approval, blocked, paused, failed, rejected, cancelled`.

Transition table is code (`mos/workflow/state_machine.py`, built in P2: a pure function tested over every pair of states; `mos/workflow/service.py` applies it with the guards below, an audit event and an outbox event in one transaction, and an optimistic lock so two writers cannot both move an item), with guards:
- `qa_review → approved` requires ≥1 passing review by a reviewer ≠ creator, and all blocking deterministic checks green.
- `approved → scheduled/executing` requires Action Gateway decision `allow`.
- `executing → completed` requires external verification (publication confirmed, spend confirmed, website change verified).
- Any → `paused` when a covering pause switch is active; resume restores prior state.
- Built guards (P2): creator ≠ approver on `qa_review → approved`; `awaiting_approval → approved` only by a person with `approvals.decide` who is not the creator; `approved → scheduled/executing` needs an ActionRequest for the same brand that was allowed, or that needed approval and a person approved that payload; `executing → completed` needs a `verification_ref`; holds, exits, rejections and revisions need a reason; a task's fourth revision is refused (escalate). Not yet: QA review records and deterministic checks for `qa_review → approved` (P4), pausing items automatically when a pause switch covers them.

### Task graph scheduler (as built, P2, 2.2.3 and 2.2.5)
`TaskGraph` (`mos.orchestration.task_graph`) runs one workflow instance's agent tasks in dependency order. Each round reads the graph in one transaction: an agent task that has not started runs once every task it depends on is approved or past approval (downstream work builds on reviewed output); a dependency that failed, was rejected or was cancelled cancels its dependents with the reason; the spend guard halts the graph. Ready tasks run as `AgentTask` children, at most `max_parallel` at once. A run ends when nothing more can run without people (reviews, people's tasks), and reports what ran, what was cancelled and how many tasks still wait. A graph claims its workflow instance the first time it reads it (`temporal_workflow_id = task-graph:<instance>`, audited as `workflow.driver_claimed`); an instance another workflow drives (the weekly review) is left alone (`driven_elsewhere`). Outbox events about a claimed run carry `driver`, and the outbox relay wakes the graph when more may run: a task approved or moved on, a task that failed, was rejected or was cancelled, a new task, or the run resumed from a hold. A running graph gets the `graph_changed` signal and reads its graph again before it ends; an ended one starts again under the same id (signal-with-start). Restarts use the default limits (4 in parallel, the USD 2 spend guard over the run's whole spend), which can only be stricter than a custom start.

### Workflow runs page (as built, P2, 2.2.6)
`/o/{o}/b/{b}/workflows` lists a brand's runs (all, running, paused or blocked, ended) with task counts per state. A run's page lays its task graph out in columns by depth: each task shows who works on it (an agent and its pinned version, or a person), what it waits for, its state, how its agent runs ended and what they cost. People with `governance.manage` can pause a run with a reason and resume it to the state it was paused in; both are state machine transitions with audit and outbox events, and refuse a run that changed since the page showed it. A paused run starts nothing new, because the scheduler only runs tasks of runs that are not held; tasks already running finish. Resuming wakes the run's task graph through the relay. Both pages update live: the API reads the organization's Redis stream, which the outbox relay writes, and sends a server-sent event for each workflow, task or agent event of the brand (or run); the web server passes the stream through with the session's token, and the page re-renders its server components after a burst of events settles. Events carry only what changed (type, run, entity, state); the page reads everything else from the API again. Each connection ends after 5 minutes and reconnects with `Last-Event-ID`, which checks the person's access again. Events trimmed from the stream are not replayed: the page reloads its state on every event anyway, so a reconnect that missed some still shows the current state once the next arrives.

## 4. Planning hierarchy
```
Cycle (per brand, e.g. monthly + event-triggered)
  CMO Planning Workflow
    reads: objectives+weights, budgets, verified KPIs, learning records, research opportunities
    emits: Strategy revision proposal + Campaign plans + Task graph (DAG)
  Campaign Workflow (child)  → Content Workflows (children) → Channel Adaptation → Publish Workflows
  Measurement Workflows (scheduled, independent)
  Optimization Workflow (scheduled; reads measurement; emits proposals)
```
Task graph is a DAG stored as `task` + `task_dependency`. The orchestrator topologically schedules ready tasks, runs independent ones in parallel up to per-org concurrency limits.

## 5. Triggers
- Schedules: research sweeps, sync runs, cycle planning, budget reconciliation.
- Events: new research finding above threshold, KPI anomaly, QA failure, token expiry, comment flagged high-risk, budget threshold reached, manual command.
- Every trigger creates a `workflow_instance` with `trigger_type`, `trigger_ref`.

## 6. Reliability controls
| Control | Mechanism |
|---|---|
| Idempotency | `idempotency_key` on every ActionRequest; unique index; connectors pass platform idempotency keys where supported, else pre-check + reconcile |
| Retries | Activity retry policy per type; non-retryable errors (policy deny, 4xx validation) fail fast |
| Loop guards | Max DAG depth 6, max tasks per workflow 200, max revision cycles 3 then escalate, max LLM spend per workflow (built: the `TaskGraph` spend guard sums `agent_execution.cost_nanos` over the instance's tasks; past the limit, default USD 2 until OD-03, it blocks every agent task not yet started and the instance, with the reason, for a person to decide) |
| Timeouts | Approval timers (default 48h → escalate or expire), activity start-to-close; long activities heartbeat (agent tasks: 60 s heartbeat timeout, so a killed worker's attempt is retried on another within about a minute) |
| Recovery | Temporal replay; compensations for partial multi-step actions (e.g. campaign created but ad set failed → pause campaign) |
| Concurrency | Per-org and per-connector semaphores in Redis. Built: `max_parallel` agent tasks per `TaskGraph` run (default 4, at most 20), and the agents pool's 20 concurrent activities per worker |

## 7. Approvals
Approval = Temporal signal on a waiting workflow. `approval` row records requester (agent/workflow), approver role required, policy rule that triggered it, payload snapshot hash, decision, decider, timestamp. If payload changes after approval, approval is invalidated (hash mismatch).

As built (P2, 2.2.4): `mos.governance.approvals`. The gateway opens the approval with the `needs_approval` decision, in one transaction, with a 48-hour expiry. People decide through `POST /orgs/{o}/brands/{b}/approvals/{id}/decision` (`approvals.decide`, brand access, not the requester, a reason to reject). Before executing, the caller passes the hash of the content it holds now to `approvals.authorize`: a mismatch voids the approval (`payload_changed`), and execution tokens are issued and redeemed only while the approval is approved. Decisions emit `governance.approval.decided` outbox events. The `ApprovalWait` workflow (id `approval:<approval id>`) waits for the `approval_decided` signal, rechecks Postgres every 15 minutes in case a signal was missed, and expires the approval at its deadline; the outbox relay starts it for every approval and sends the signal. A workflow that submitted the action will learn the decision from a relayed signal of its own (with publishing, P4/P5). Escalation before expiry waits for notifications.

## 8. Multi-objective decision engine (used by CMO and Optimization)
Inputs: objective set with normalized weights (PRODUCT_REQUIREMENTS.md §5), floor constraints, KPI calculations with confidence classes, candidate actions with expected effect estimates.
Steps:
1. Data sufficiency gate: drop KPIs that are `unavailable`, below min sample, or stale beyond freshness SLA → those objectives marked "insufficient evidence".
2. Normalize each KPI to progress-to-target `p = (actual − baseline) / (target − baseline)`, clamped [−1, 2].
3. Composite = Σ w_i · p_i over objectives with sufficient evidence; weights re-normalized over that subset and **the subset is displayed**.
4. Constraint check: any floor breached → actions that worsen it are excluded.
5. Intervention threshold + hysteresis: act only if expected improvement > threshold and the signal persisted ≥ N periods (configurable; default 2) and outside learning periods.
6. Output: ranked proposals with components, weights version, data references, uncertainty. Never a single bare score.

## 9. Conflict resolution
Conflicts (two campaigns competing for the same budget, slot, or audience) are detected by deterministic rules; CMO proposes resolution; resource/budget conflicts beyond autonomy go to approval.

## 10. Human-in-the-loop surfaces
Approval queue, revision requests with comments (fed back to agents as structured feedback), manual override of any proposal, and "explain" on every decision (inputs, rule, model output, evidence).
