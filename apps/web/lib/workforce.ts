/**
 * The AI workforce (AGENT_ARCHITECTURE.md §2, backlog 2.3.6): names for agents and
 * departments, how an execution ended, and where a version stands with its evals.
 */
import type { components } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import type { ArtName } from "./art";
import { actionName, departmentName, departmentTerm, DEPARTMENTS, words } from "./names";
import { count } from "@/lib/numbers";

export type Workforce = components["schemas"]["WorkforceOut"];
export type AgentSummary = components["schemas"]["AgentSummaryOut"];
export type AgentDetail = components["schemas"]["AgentDetailOut"];
export type AgentVersion = components["schemas"]["AgentVersionOut"];
export type Execution = components["schemas"]["ExecutionOut"];
export type Activity = components["schemas"]["ActivityOut"];
export type Standing = components["schemas"]["EvaluationOut"]["standing"];
export type ExecutionDetail = components["schemas"]["ExecutionDetailOut"];
export type ModelCall = components["schemas"]["ModelCallOut"];

/** Department names in plain words; `departmentTerm` gives the marketing name. */
export const DEPARTMENT_NAME: Record<string, string> = Object.fromEntries(
  Object.entries(DEPARTMENTS).map(([key, d]) => [key, d.name]),
);

export { departmentName, departmentTerm };

/** "d10.data_analyst" → "Data analyst"; "cmo.planner" → "CMO planner". */
export function agentName(id: string): string {
  const [prefix, rest] = id.split(".", 2);
  if (!rest) return id;
  const name = words(rest);
  return prefix === "cmo" ? `CMO ${name.toLowerCase()}` : name;
}

/**
 * What each AI helper does, in the app's own words (Goals, Ideas, main version, approved
 * statements). The definition's `role` is written for the model and the engineers; a helper
 * not listed here shows that.
 */
const AGENT_DOES: Record<string, string> = {
  "cmo.planner": "Turns your goals, and how much each one matters, into the next few weeks of work for the team.",
  "cmo.monthly_planner":
    "Drafts a month of calendar entries from your goals, strategy, campaigns, ideas and research. You approve the plan.",
  "d0.assistant":
    "Answers your questions in the chat from your own data, takes you to the right page, and offers jobs you confirm.",
  "d2.brand_profiler":
    "Reads your website and suggests brand guidelines: how you sound, what you stand for, the words you use. You confirm each one.",
  "d2.keyword_analyst":
    "Groups what people type into Google to find you, so you see what they want and where the demand is.",
  "d2.market_researcher":
    "Answers a question about your market, competitors or customers from your saved sources, and cites what it read.",
  "d3.opportunity_analyst": "Turns research findings into ideas worth posting about, each with its evidence, for you to accept.",
  "d4.copywriter":
    "Writes the main version of each piece in your brand's voice, using only your approved statements and confirmed facts.",
  "d4.social_writer": "Reshapes the main version for each channel, within that channel's limits, without adding new promises.",
  "d5.brand_guardian": "Checks every draft against your brand guidelines and approved statements before anyone approves it.",
  "d5.content_critic": "Reads every draft like a demanding editor: spelling, the opening line, the call to action, fit for the channel, and words a voice could say wrong. Says exactly how to make it better.",
  "d5.community_writer":
    "Drafts a helpful reply to a community thread, saying plainly that it comes from your brand. A person approves and posts it.",
  "d7.seo_strategist":
    "Reads your site's check-up and search numbers, then suggests better page titles and descriptions for you to accept.",
  "d8.media_buyer":
    "Watches how your ads spend and perform, and proposes to pause, restart or re-budget them, with the numbers behind each call.",
  "d9.community_manager": "Reads comments on your posts, sorts them, and drafts replies in your voice for a person to edit and send.",
  "d10.data_analyst": "Explains your results in plain words, and shows where every number came from.",
};

/** The 3D picture on each helper's tile (lib/art.ts); one not listed shows the robot. */
const AGENT_ART: Record<string, ArtName> = {
  "cmo.planner": "compass",
  "cmo.monthly_planner": "calendar",
  "d0.assistant": "sparkles",
  "d2.brand_profiler": "palette",
  "d2.keyword_analyst": "search",
  "d2.market_researcher": "binoculars",
  "d3.opportunity_analyst": "lightbulb",
  "d4.copywriter": "notebook-pen",
  "d4.social_writer": "megaphone",
  "d5.brand_guardian": "shield-check",
  "d5.content_critic": "notebook-pen",
  "d5.community_writer": "messages-square",
  "d7.seo_strategist": "globe",
  "d8.media_buyer": "coins",
  "d9.community_manager": "message-circle",
  "d10.data_analyst": "chart-column",
};

export const agentArt = (id: string): ArtName => AGENT_ART[id] ?? "bot";

export const agentDoes = (id: string, role: string): string => AGENT_DOES[id] ?? role;

/** What a helper is judged on (its definition's performance objectives), in plain words. */
export const OBJECTIVE_LABEL: Record<string, string> = {
  ad_decision_outcome_met_rate: "ad decisions that did what they promised",
  ad_proposals_approved_rate: "ad proposals approved",
  answers_kept_rate: "answers kept",
  answers_sent_without_a_person_rate: "answers sent without a person",
  approved_without_changes_rate: "approved without changes",
  category_changed_by_person_rate: "sortings a person changed",
  clips_posted_rate: "clips that were posted",
  citation_refusal_rate: "claims refused for want of a source",
  drafts_approved_without_changes_rate: "drafts approved without changes",
  entries_kept_rate: "calendar entries kept",
  false_block_rate: "work stopped by mistake",
  findings_accepted_rate: "findings accepted",
  handed_to_a_person_rate: "conversations handed to a person",
  human_override_rate: "decisions a person overruled",
  items_kept_rate: "items kept",
  made_without_changes_rate: "made without changes",
  opportunities_accepted_rate: "opportunities accepted",
  opportunity_refusal_rate: "opportunities turned down",
  page_clicks_after_change: "clicks on a page after it changed",
  pages_opened_rate: "pages opened",
  plan_acceptance_rate: "plans accepted",
  prompt_kept_rate: "picture descriptions kept",
  proposals_accepted_rate: "proposals accepted",
  proposals_confirmed_rate: "proposals confirmed",
  qa_agreement_with_humans: "quality checks a person agrees with",
  qa_first_pass_rate: "passes quality checks first time",
  replies_held_rate: "replies held back",
  replies_removed_by_moderators_rate: "replies removed by moderators",
  replies_sent_without_changes_rate: "replies sent without changes",
  seo_proposals_accepted_rate: "search proposals accepted",
  strategy_approval_rate: "strategies approved",
  unsupported_number_rate: "numbers without a source",
};

/** "qa_first_pass_rate" → "passes quality checks first time"; an unknown one in words. */
export function objectiveLabel(key: string): string {
  return OBJECTIVE_LABEL[key] ?? words(key.replace(/_rate$/, "")).toLowerCase();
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
  llm_structured: "AI model that answers in a fixed format",
  llm_tool_loop: "AI model that may look things up (read-only)",
  deterministic: "Fixed rules in code, no AI model",
  hybrid: "Fixed checks in code around an AI model",
};

export const STANDING: Record<
  Standing,
  { label: string; tone: Tone; hint: string }
> = {
  passed: {
    label: "Passed its tests",
    tone: "success",
    hint: "Scored at least 80% on its test questions.",
  },
  failed: {
    label: "Failed its tests",
    tone: "danger",
    hint: "Scored below 80% on its test questions.",
  },
  outdated: {
    label: "Tests out of date",
    tone: "warning",
    hint: "The recorded results are for an earlier wording of this version.",
  },
  exempt: {
    label: "Not evaluated yet",
    tone: "warning",
    hint: "Switched on before its tests could run. They run once an AI model key is set up.",
  },
  missing: {
    label: "No test results",
    tone: "danger",
    hint: "A version in use needs test results.",
  },
  not_required: {
    label: "Not required",
    tone: "neutral",
    hint: "Drafts and retired versions need no test results.",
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
  escalated: { label: "Handed over", tone: "warning" },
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

// The people a run is handed to, as the app says it (mos.orchestration.agent_tasks.ESCALATION_WHO).
const ESCALATION_WHO: Record<string, string> = {
  "human.marketer": "a marketer on your team",
  "human.approver": "an approver on your team",
  "human.analyst": "an analyst on your team",
  "human.owner": "the business owner",
};

/** Escalations go to another agent or to a person with a role ("human.analyst" → "an analyst on your team"). */
export function escalationLabel(target: string): string {
  if (!target.startsWith("human.")) return agentName(target);
  return ESCALATION_WHO[target] ?? "a person on your team";
}

// Why a run ended as it did, in plain words (agent_tasks.ESCALATION_WHY and the runtime's other reasons).
const REASON: Record<string, string> = {
  validation_failed: "Its draft did not pass the app's checks",
  invalid_output: "Its answer was not in a form the app can use",
  refused: "The AI would not write this one",
  over_budget: "Finishing it would have cost more than this task is allowed",
  step_limit: "It ran out of steps before it finished",
  quota_exceeded: "Your organization has used up its AI spending limit for now",
  unavailable: "The AI service did not answer",
  rejected: "The AI service turned the request down",
};

/** A run's reason code ("invalid_output") as a sentence people read. */
export const reasonLabel = (reason: string): string => REASON[reason] ?? "The AI could not finish it";

// What each look-up's outcome means.
const TOOL_OUTCOME: Record<string, string> = {
  ok: "answered",
  refused: "refused: not one of its look-ups",
  invalid_arguments: "refused: asked the wrong way",
  error: "failed",
};

/** One look-up as "Read the brand's approved claims…: answered". The API names the tool in words (label). */
export function lookupLabel(call: Record<string, unknown>): string {
  const label = typeof call.label === "string" && call.label ? call.label : "A look-up the app does not know";
  const outcome = String(call.outcome ?? "");
  return `${label}: ${TOOL_OUTCOME[outcome] ?? words(outcome).toLowerCase()}`;
}

/** An action or a pattern of them: "ads.*" reads "Every ads action". */
const actionPattern = (pattern: string): string =>
  pattern.endsWith(".*") ? `Every ${words(pattern.slice(0, -2)).toLowerCase()} action` : actionName(pattern);

/** What agents may never ask for: ["*"] reads "Every action". */
export const prohibitedLabel = (patterns: readonly string[]): string =>
  patterns.includes("*") ? "Every action" : patterns.map(actionPattern).join(", ");

/** Actions a workflow may submit to the gateway for the agent; the gateway still decides. */
export const requestedLabel = (keys: readonly string[]): string =>
  keys.length ? keys.map(actionName).join(", ") : "Nothing";

/** Who asked for an execution, in words: a person, the review steps, another agent. */
export function requesterLabel(type: string, ref: string | null): string {
  if (type === "user") return "A person";
  if (type === "workflow") return "Review steps";
  if (type === "agent" && ref) return agentName(ref.split("@")[0]!);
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
    ["A rule flags it", escalation.on_policy_flag],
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
  const n = (v: number) => count(v);
  const cache = [
    call.cache_read_tokens ? `${n(call.cache_read_tokens)} from cache` : "",
    call.cache_write_tokens ? `${n(call.cache_write_tokens)} cached` : "",
  ].filter(Boolean);
  return [`${n(call.input_tokens)} in, ${n(call.output_tokens)} out`, ...cache].join(", ");
}

const UUID_TEXT = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const isId = (key: string, value: unknown): boolean =>
  key === "id" || key.endsWith("_id") || key.endsWith("_ids") || (typeof value === "string" && UUID_TEXT.test(value));

function valueText(value: unknown): string {
  if (value === null || value === undefined || value === "") return "None";
  if (typeof value === "string") return value;
  if (typeof value === "number") return count(value);
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (Array.isArray(value)) return value.length ? value.map(valueText).join("; ") : "None";
  if (typeof value === "object") {
    const shown = Object.entries(value as Record<string, unknown>).filter(([k, v]) => !isId(k, v));
    return shown.map(([k, v]) => `${words(k)}: ${valueText(v)}`).join(" · ");
  }
  return String(value);
}

/** An agent's answer as labelled lines people read: field names in words, internal ids left out. */
export function outputFields(output: unknown): [string, string][] {
  if (output === null || typeof output !== "object" || Array.isArray(output)) return [["Answer", valueText(output)]];
  return Object.entries(output as Record<string, unknown>)
    .filter(([key, value]) => !isId(key, value))
    .map(([key, value]) => [words(key), valueText(value)]);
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
