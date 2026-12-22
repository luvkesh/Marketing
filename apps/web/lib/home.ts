/**
 * The brand's home (UI_UX_DESIGN_SYSTEM.md §7, in plain words): what needs the person,
 * whether the AI is on, how the goals stand and what the AI did lately. These helpers
 * only decide what to show; every number comes from the API in its MetricValue envelope.
 */
import type { Tone } from "@mos/ui";

import { todayIn } from "./when";

export interface SetupStep {
  key: string;
  label: string;
  /** The platform's or marketer's name for it, when the plain label differs. */
  term?: { term: string; explanation: string };
  done: boolean;
  detail: string;
  /** The brand page where the step is done. */
  segment: string;
}

interface SetupInput {
  profile: { version: number } | null;
  guidelines: { confirmed: readonly unknown[]; missing_sections: readonly unknown[]; pending_proposals: readonly unknown[] };
  objectives: readonly { missing: readonly unknown[] }[];
  weights: { version: number | null };
  readyDocuments: number;
  confirmedFacts: number;
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** The five things a brand needs before the AI can plan for it, in the order to do them. */
export function setupSteps(input: SetupInput): SetupStep[] {
  const { profile, guidelines, objectives, weights } = input;
  const incomplete = objectives.filter((o) => o.missing.length > 0).length;
  const sections = guidelines.confirmed.length + guidelines.missing_sections.length;
  const proposals = guidelines.pending_proposals.length;
  return [
    {
      key: "profile",
      label: "Company profile",
      done: profile !== null,
      detail: profile ? `Saved (version ${profile.version})` : "Not started",
      segment: "company",
    },
    {
      key: "guidelines",
      label: "Brand guidelines",
      done: guidelines.missing_sections.length === 0,
      detail: `${guidelines.confirmed.length} of ${sections} sections confirmed${
        proposals ? `, ${count(proposals, "AI suggestion", "AI suggestions")} waiting` : ""
      }`,
      segment: "guidelines",
    },
    {
      key: "goals",
      label: "Goals and targets",
      term: {
        term: "Objectives and KPI targets",
        explanation: "What the business wants, and the numbers that show it is getting there.",
      },
      done: objectives.length > 0 && incomplete === 0,
      detail:
        objectives.length === 0
          ? "No goals yet"
          : `${count(objectives.length, "goal", "goals")}${incomplete ? `, ${incomplete} still missing targets or limits` : ""}`,
      segment: "objectives",
    },
    {
      key: "weights",
      label: "Which goals matter most",
      term: { term: "Objective weights", explanation: "How the AI splits its effort between your goals." },
      done: weights.version !== null,
      detail: weights.version ? `Saved (version ${weights.version})` : "Not set",
      segment: "objectives",
    },
    {
      key: "knowledge",
      label: "What the AI knows about you",
      term: { term: "Knowledge base", explanation: "Documents and facts the AI may quote, and nothing else." },
      done: input.readyDocuments > 0,
      detail: `${count(input.readyDocuments, "document", "documents")} it can search, ${count(
        input.confirmedFacts,
        "confirmed fact",
        "confirmed facts",
      )}`,
      segment: "knowledge",
    },
  ];
}

/** "5 setup steps left …" or that setup is done. */
export function setupSummary(steps: readonly SetupStep[]): string {
  const left = steps.filter((s) => !s.done).length;
  if (left === 0) return "Good to see you. Here's what needs you today, and how your marketing is doing.";
  return `${count(left, "setup step", "setup steps")} left, then your AI team can start planning for you.`;
}

/** How the controls decided something the AI asked to do. */
export const DECISION: Record<string, { label: string; tone: Tone }> = {
  allow: { label: "Went ahead", tone: "success" },
  needs_approval: { label: "Asked for approval", tone: "warning" },
  deny: { label: "Stopped", tone: "danger" },
};

export const decisionOf = (decision: string): { label: string; tone: Tone } =>
  DECISION[decision] ?? { label: decision.replaceAll("_", " "), tone: "neutral" };

/** The calendar month holding `today` on the brand's clock: its first and last day. */
export function monthOf(today: Date, timeZone: string): { start: string; end: string; label: string } {
  const day = todayIn(timeZone, today);
  const [y, m] = day.split("-").map(Number) as [number, number];
  const last = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const mm = String(m).padStart(2, "0");
  const label = new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString("en-IN", {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });
  return { start: `${y}-${mm}-01`, end: `${y}-${mm}-${String(last).padStart(2, "0")}`, label };
}

/** "Data for 12 of 31 days" when a month is only partly covered; null when it is whole or empty. */
export function coverage(point: { days: number; days_with_data: number }): string | null {
  if (point.days_with_data === 0 || point.days_with_data >= point.days) return null;
  return `Data for ${point.days_with_data} of ${point.days} days`;
}

/**
 * The Home checks that could not be read this time, in words ("posts, budgets"), so the
 * "Needs attention" card never reads as all clear when it simply could not look. Null in
 * a part means it could not be read (missing is not zero).
 */
export function unreadChecks(parts: Readonly<Record<string, unknown>>): string[] {
  return Object.entries(parts)
    .filter(([, value]) => value === null)
    .map(([name]) => name);
}

/** The line shown when some checks could not be read, or null when every one was. */
export function unreadLine(names: readonly string[]): string | null {
  if (names.length === 0) return null;
  const list = names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
  return `We couldn't check ${list} just now, so something there may need you. Reload the page in a moment.`;
}
