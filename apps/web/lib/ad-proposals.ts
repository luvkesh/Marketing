/**
 * Decisions the paid media agent proposes (backlog 7.4.4 and 7.4.5): each waits for a
 * person, who approves it (it is then asked of the Action Gateway as that person, like
 * their own decision) or rejects it. The agent never changes a campaign itself.
 */
import type { AdDecision } from "./ads";

export type AgentNotes = {
  confidence: "low" | "medium" | "high" | null;
  warnings: string[];
  campaignVersion: number | null;
};

/** The agent's proposals still waiting for a person, oldest first. */
export const waitingProposals = (decisions: AdDecision[]): AdDecision[] =>
  decisions.filter((d) => d.proposed_by_type === "agent" && d.status === "proposed");

export function notesOf(d: Pick<AdDecision, "agent_notes">): AgentNotes {
  const raw = (d.agent_notes ?? {}) as Record<string, unknown>;
  const c = raw.confidence;
  return {
    confidence: c === "low" || c === "medium" || c === "high" ? c : null,
    warnings: Array.isArray(raw.warnings) ? raw.warnings.filter((w): w is string => typeof w === "string") : [],
    campaignVersion: typeof raw.campaign_version === "number" ? raw.campaign_version : null,
  };
}

// The checks' warnings in plain words; the code is kept for anything not listed.
const WARNINGS: Record<string, string> = {
  over_change_limit: "Moves the budget more than the routine limit of 20% a day: look closely before approving.",
};

export function warningLine(raw: string): string {
  const [code, ...rest] = raw.split(": ");
  const plain = WARNINGS[code ?? ""];
  return plain ? `${plain} (${rest.join(": ")})` : raw;
}

/** Whether the campaign changed since the agent proposed this: then it is refused. */
export const outdated = (d: Pick<AdDecision, "agent_notes">, version: number): boolean => {
  const at = notesOf(d).campaignVersion;
  return at !== null && at !== version;
};

export const CONFIDENCE_LABEL: Record<NonNullable<AgentNotes["confidence"]>, string> = {
  low: "The agent is not very sure",
  medium: "The agent is fairly sure",
  high: "The agent is sure",
};
