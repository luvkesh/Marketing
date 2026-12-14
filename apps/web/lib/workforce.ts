/**
 * The AI workforce (AGENT_ARCHITECTURE.md §2, backlog 2.3.6): names for agents and
 * departments, how an execution ended, and where a version stands with its evals.
 */
import type { components } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { words } from "./autonomy";

export type Workforce = components["schemas"]["WorkforceOut"];
export type AgentSummary = components["schemas"]["AgentSummaryOut"];
export type AgentDetail = components["schemas"]["AgentDetailOut"];
export type AgentVersion = components["schemas"]["AgentVersionOut"];
export type Execution = components["schemas"]["ExecutionOut"];
export type Activity = components["schemas"]["ActivityOut"];
export type Standing = components["schemas"]["EvaluationOut"]["standing"];
export type ExecutionDetail = components["schemas"]["ExecutionDetailOut"];
export type ModelCall = components["schemas"]["ModelCallOut"];

export const DEPARTMENT_NAME: Record<string, string> = {
  executive_strategy: "Executive strategy",
  research: "Research and intelligence",
  content_strategy: "Content strategy",
  creative_production: "Creative production",
  qa_governance: "QA and brand governance",
  organic_social: "Organic social",
  website_seo: "Website, SEO and owned media",
  paid_media: "Paid media",
  community: "Community and reputation",
  analytics: "Analytics",
  experimentation: "Experimentation",
  governance: "Governance",
};

export const departmentName = (key: string): string =>
  DEPARTMENT_NAME[key] ?? words(key);

/** "d10.data_analyst" → "Data analyst"; "cmo.planner" → "CMO planner". */
export function agentName(id: string): string {
  const [prefix, rest] = id.split(".", 2);
  if (!rest) return id;
  const name = words(rest);
  return prefix === "cmo" ? `CMO ${name.toLowerCase()}` : name;
}

export const VERSION_STATUS: Record<
  AgentVersion["status"],
  { label: string; tone: Tone }
> = {
  active: { label: "Active", tone: "success" },
  draft: { label: "Draft", tone: "neutral" },
  retired: { label: "Retired", tone: "neutral" },
};

export const RUNTIME_LABEL: Record<string, string> = {
  llm_structured: "Model with a structured answer",
  llm_tool_loop: "Model with read-only tools",
  deterministic: "Code only, no model",
  hybrid: "Code checks around a model",
};

export const STANDING: Record<
  Standing,
  { label: string; tone: Tone; hint: string }
> = {
  passed: {
    label: "Passed evals",
    tone: "success",
    hint: "Scored at least 80% on its eval set.",
  },
  failed: {
    label: "Failed evals",
    tone: "danger",
    hint: "Scored below 80% on its eval set.",
  },
  outdated: {
    label: "Evals out of date",
    tone: "warning",
    hint: "The recorded results are for an earlier wording of this version.",
  },
  exempt: {
    label: "Not evaluated yet",
    tone: "warning",
    hint: "Activated before evaluations could run. They run once a model provider key is set up.",
  },
  missing: {
    label: "No eval results",
    tone: "danger",
    hint: "An active version needs eval results.",
  },
  not_required: {
    label: "Not required",
    tone: "neutral",
    hint: "Drafts and retired versions need no eval results.",
  },
};

export const EXECUTION_STATUSES = [
  "succeeded",
  "escalated",
  "failed",
  "blocked",
] as const;
export type ExecutionStatus = (typeof EXECUTION_STATUSES)[number];

const STATUS: Record<ExecutionStatus, { label: string; tone: Tone }> = {
  succeeded: { label: "Succeeded", tone: "success" },
  escalated: { label: "Escalated", tone: "warning" },
  failed: { label: "Failed", tone: "danger" },
  blocked: { label: "Blocked", tone: "danger" },
};

const isStatus = (value: string): value is ExecutionStatus =>
  (EXECUTION_STATUSES as readonly string[]).includes(value);

export const statusLabel = (status: string): string =>
  isStatus(status) ? STATUS[status].label : words(status);
export const statusTone = (status: string): Tone =>
  isStatus(status) ? STATUS[status].tone : "neutral";

/** The executions filter from the page's search parameters; anything else shows all. */
export function statusFrom(
  value: string | string[] | undefined,
): ExecutionStatus | null {
  const v = Array.isArray(value) ? value[0] : value;
  return v && isStatus(v) ? v : null;
}

/** "3 runs: 2 succeeded, 1 escalated"; "No runs". */
export function activityLabel(activity: Activity): string {
  if (activity.executions === 0) return "No runs";
  const parts = EXECUTION_STATUSES.filter((s) => activity.by_status[s]).map(
    (s) => `${activity.by_status[s]} ${STATUS[s].label.toLowerCase()}`,
  );
  return `${activity.executions} run${activity.executions === 1 ? "" : "s"}: ${parts.join(", ")}`;
}

/** 25 → "25 ms", 1_250 → "1.3 s", 125_000 → "2 min 5 s". */
export function durationLabel(ms: number): string {
  if (ms < 1000) return `${ms} ms`;
  const tenths = Math.round(ms / 100);
  if (tenths < 600) return `${(tenths / 10).toFixed(1)} s`;
  const seconds = Math.round(ms / 1000);
  return `${Math.floor(seconds / 60)} min ${seconds % 60} s`;
}

/** Escalations go to another agent or to a person with a role ("human.analyst"). */
export function escalationLabel(target: string): string {
  return target.startsWith("human.")
    ? `A person (${target.slice("human.".length)})`
    : agentName(target);
}

/** What agents may never ask for: ["*"] reads "Every action". */
export const prohibitedLabel = (patterns: readonly string[]): string =>
  patterns.includes("*") ? "Every action" : patterns.join(", ");

/** Actions a workflow may submit to the gateway for the agent; the gateway still decides. */
export const requestedLabel = (keys: readonly string[]): string =>
  keys.length ? keys.join(", ") : "Nothing";

/** "Workflow", "Weekly review (workflow)" and the like, from who asked for an execution. */
export function requesterLabel(type: string, ref: string | null): string {
  const kind = words(type);
  return ref ? `${kind}: ${ref}` : kind;
}

/** The version people see first: the current one, else the newest. */
export function shownVersion(detail: AgentDetail): AgentVersion | undefined {
  return (
    detail.versions.find((v) => v.version === detail.current_version) ??
    detail.versions[0]
  );
}

/** Instructions are hard-wrapped in their files: paragraphs, each on one line. */
export function paragraphs(text: string): string[] {
  return text
    .split(/\n\s*\n/)
    .map((p) => p.replace(/\s*\n\s*/g, " ").trim())
    .filter(Boolean);
}

/** Who takes over, and when: [["Invalid answer", "A person (analyst)"], …]. */
export function handovers(escalation: AgentVersion["escalation"]): [string, string][] {
  const found: [string, string | null][] = [
    ["Invalid answer", escalation.on_invalid_output],
    ["Unsure", escalation.on_low_confidence],
    ["Policy flag", escalation.on_policy_flag],
  ];
  return found.flatMap(([when, target]) => (target ? [[when, escalationLabel(target)] as [string, string]] : []));
}

const REDACTION_NAME: Record<string, [string, string]> = {
  secret: ["secret", "secrets"],
  email: ["email address", "email addresses"],
  upi: ["UPI ID", "UPI IDs"],
  card: ["card number", "card numbers"],
  aadhaar: ["Aadhaar number", "Aadhaar numbers"],
  phone: ["phone number", "phone numbers"],
  pan: ["PAN", "PANs"],
  ip: ["IP address", "IP addresses"],
};

/** {"email": 2, "phone": 1} → "2 email addresses and 1 phone number removed". */
export function redactionLabel(redactions: Record<string, number>): string {
  const parts = Object.entries(redactions)
    .filter(([, n]) => n > 0)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([kind, n]) => {
      const [one, many] = REDACTION_NAME[kind] ?? [words(kind).toLowerCase(), `${words(kind).toLowerCase()}s`];
      return `${n} ${n === 1 ? one : many}`;
    });
  if (parts.length === 0) return "Nothing needed removing";
  const list = parts.length === 1 ? parts[0]! : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)!}`;
  return `${list} removed`;
}

/** "1,000 in, 100 out" with cache reads and writes when there were any. */
export function tokensLabel(call: Pick<ModelCall, "input_tokens" | "output_tokens" | "cache_read_tokens" | "cache_write_tokens">): string {
  const n = (v: number) => v.toLocaleString("en-IN");
  const cache = [
    call.cache_read_tokens ? `${n(call.cache_read_tokens)} from cache` : "",
    call.cache_write_tokens ? `${n(call.cache_write_tokens)} cached` : "",
  ].filter(Boolean);
  return [`${n(call.input_tokens)} in, ${n(call.output_tokens)} out`, ...cache].join(", ");
}

/** A check's finding as "key: value" pairs, whatever shape its agent gives it. */
export function findingText(finding: unknown): string {
  if (finding === null || typeof finding !== "object" || Array.isArray(finding)) return JSON.stringify(finding);
  return Object.entries(finding as Record<string, unknown>)
    .map(([key, value]) => `${words(key)}: ${typeof value === "string" ? value : JSON.stringify(value)}`)
    .join(" · ");
}

/** Output-check issues as the runtime records them: {version, issues: [{code, severity, path, detail}]}. */
export function issues(validation: Record<string, unknown>): { code: string; severity: string; path: string; detail: string }[] {
  const found = validation.issues;
  if (!Array.isArray(found)) return [];
  return found.map((i: unknown) => {
    const issue = (i && typeof i === "object" ? i : {}) as Record<string, unknown>;
    return {
      code: String(issue.code ?? ""),
      severity: String(issue.severity ?? ""),
      path: String(issue.path ?? ""),
      detail: String(issue.detail ?? ""),
    };
  });
}
