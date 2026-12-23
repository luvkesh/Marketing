/**
 * Workflow runs (ORCHESTRATION_DESIGN.md §3, backlog 2.2.6): labels for run and task states,
 * and laying a run's task graph out in columns by depth.
 */
import type { components } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { formatNanos } from "./costs";
import { agentName } from "./workforce";

export type RunSummary = components["schemas"]["RunSummaryOut"];
export type RunDetail = components["schemas"]["RunDetailOut"];
export type RunTask = components["schemas"]["TaskOut"];
export type RunStatus = "active" | "held" | "ended" | "all";

export const RUN_STATUSES: readonly RunStatus[] = ["all", "active", "held", "ended"];

export const RUN_STATUS_LABEL: Record<RunStatus, string> = {
  all: "All",
  active: "Running",
  held: "Paused or blocked",
  ended: "Finished",
};

/** The empty list's title under each filter. */
export const RUN_EMPTY_TITLE: Record<RunStatus, string> = {
  all: "Nothing running yet",
  active: "Nothing running right now",
  held: "Nothing paused or blocked",
  ended: "Nothing finished yet",
};

/** The state machine's order (mos.workflow.state_machine), used to list task counts. */
export const STATES = [
  "draft",
  "planned",
  "assigned",
  "in_progress",
  "qa_review",
  "revision_required",
  "approved",
  "awaiting_approval",
  "scheduled",
  "executing",
  "completed",
  "measuring",
  "optimizing",
  "archived",
  "blocked",
  "paused",
  "failed",
  "rejected",
  "cancelled",
] as const;

const TONE: Record<string, Tone> = {
  assigned: "accent",
  in_progress: "accent",
  scheduled: "accent",
  executing: "accent",
  qa_review: "info",
  revision_required: "info",
  approved: "info",
  awaiting_approval: "info",
  completed: "success",
  measuring: "success",
  optimizing: "success",
  archived: "success",
  blocked: "warning",
  paused: "warning",
  failed: "danger",
  rejected: "danger",
};

export const stateTone = (state: string): Tone => TONE[state] ?? "neutral";

/** Task and run states in everyday words (the state machine's names stay in the API). */
const STATE_LABEL: Record<string, string> = {
  qa_review: "Being checked",
  revision_required: "Needs changes",
  awaiting_approval: "Waiting for approval",
  executing: "Running",
  completed: "Done",
  measuring: "Measuring results",
  optimizing: "Being improved",
  escalated: "Handed over",
  // Who or what started a run.
  schedule: "A schedule",
  event: "Something that happened",
  manual: "A person",
  user: "A person",
};

/** "in_progress" → "In progress", "qa_review" → "Being checked". */
export function stateLabel(state: string): string {
  const known = STATE_LABEL[state];
  if (known) return known;
  const words = state.replaceAll("_", " ").replace(/^qa\b/, "QA");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/**
 * Who or what started a run, in words. A run started by hand names a person only when a
 * person's account started it (`created_by` "user:<id>"); a seeded or system run says so
 * instead of "A person" (t1 #8).
 */
export function startedBy(run: { trigger_type: string; created_by: string }): string {
  if (run.trigger_type === "schedule" || run.trigger_type === "event") return stateLabel(run.trigger_type);
  const [kind, id] = run.created_by.split(":", 2);
  const someone = id !== undefined && id !== "" && id !== "None" && id !== "null";
  if (kind === "user" && someone) return "A person";
  if (kind === "agent" && someone) return "An AI teammate";
  return "The system";
}

/** "weekly_review", 1 → "Weekly review (version 1)". */
export function runLabel(key: string, version: number): string {
  return `${stateLabel(key.replaceAll(".", " "))} (version ${version})`;
}

export function runStatusFrom(value: string | string[] | undefined): RunStatus {
  const v = Array.isArray(value) ? value[0] : value;
  return RUN_STATUSES.find((s) => s === v) ?? "all";
}

/** "3 tasks: 2 draft, 1 planned", in state machine order. */
export function taskCounts(tasks: Record<string, number>): string {
  const total = Object.values(tasks).reduce((sum, n) => sum + n, 0);
  if (total === 0) return "No tasks yet";
  const known: readonly string[] = STATES;
  const order = [...STATES, ...Object.keys(tasks).filter((s) => !known.includes(s)).sort()];
  const parts = order.filter((s) => tasks[s]).map((s) => `${tasks[s]} ${stateLabel(s).toLowerCase()}`);
  return `${total} task${total === 1 ? "" : "s"}: ${parts.join(", ")}`;
}

/** AI model cost in each currency, exact; "No AI cost" when nothing was recorded. */
export function spendLabel(costNanos: Record<string, number>): string {
  const entries = Object.entries(costNanos).sort(([a], [b]) => a.localeCompare(b));
  if (entries.length === 0) return "No AI cost";
  return entries.map(([currency, nanos]) => formatNanos(nanos, currency)).join(" + ");
}

/** Tasks pin their agent's version ("d10.data_analyst@1" → "Data analyst (AI, version 1)"); none means a person. */
export function assigneeLabel(agentKey: string | null): string {
  if (!agentKey) return "A person";
  const [id, version] = agentKey.split("@");
  return version ? `${agentName(id!)} (AI, version ${version})` : `${agentName(agentKey)} (AI)`;
}

/** Tasks in columns by depth: the first column needs nothing, each later one waits for earlier ones. */
export function layers(tasks: readonly RunTask[]): RunTask[][] {
  const byDepth = new Map<number, RunTask[]>();
  for (const task of tasks) byDepth.set(task.depth, [...(byDepth.get(task.depth) ?? []), task]);
  return [...byDepth.entries()]
    .sort(([a], [b]) => a - b)
    .map(([, column]) => [...column].sort((x, y) => x.key.localeCompare(y.key)));
}

/** Names for the task keys the workflows use (mos.orchestration, e.g. weekly_review). */
const TASK_LABEL: Record<string, string> = {
  "analyse-performance": "Analyse the week's results",
  "plan-next-week": "Plan next week",
  "brand-review": "Brand review",
  analyse: "Analyse the results",
  "sign-off": "Sign-off by a person",
};

/** A task's name for people: a known name, or its key in words ("check-links" → "Check links"). */
export function taskLabel(key: string): string {
  const known = TASK_LABEL[key];
  if (known) return known;
  const words = key.replace(/[-_.]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : key;
}

/** A person's task that is not finished: the page points to where people act. */
export function personStepOpen(task: RunTask): boolean {
  const closed = ["completed", "measuring", "optimizing", "archived", "failed", "rejected", "cancelled"];
  return task.agent_key === null && !closed.includes(task.state);
}

/** The names of the tasks a task waits for, in name order. */
export function waitsFor(task: RunTask, tasks: readonly RunTask[]): string[] {
  const names = new Map(tasks.map((t) => [t.id, taskLabel(t.key)]));
  return task.depends_on.map((id) => names.get(id) ?? "an unknown task").sort();
}

/** How the agent's latest execution ended, for a task an agent works on. */
export function executionLabel(task: RunTask): string | null {
  if (task.executions === 0) return task.agent_key ? "Not run yet" : null;
  const runs = `${task.executions} run${task.executions === 1 ? "" : "s"}`;
  const last = task.last_execution_status ? stateLabel(task.last_execution_status).toLowerCase() : "unknown";
  const why = task.last_execution_reason ? ` (${task.last_execution_reason.replaceAll("_", " ")})` : "";
  return `${runs}, last ${last}${why}`;
}

/** The confirmation shown after pausing or resuming; anything else shows nothing. */
export function heldMessage(value: string | string[] | undefined): string | null {
  const v = Array.isArray(value) ? value[0] : value;
  if (v === "paused") return "Paused. Its tasks start nothing new until you resume it.";
  if (v === "resumed") return "Resumed. Its tasks carry on from where they were.";
  return null;
}
