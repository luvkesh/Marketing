/**
 * Suggestions from the opportunity analyst (backlog 3.3.3): a person asks, the agent turns the
 * brand's findings into candidate opportunities, and each becomes an opportunity (scored in
 * code) only when a person accepts it.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

export type Suggestion = Schemas["OpportunitySuggestionOut"];
export type Candidate = Schemas["OpportunityCandidateOut"];
export type SuggestionStatus = Suggestion["status"];

/** The opportunity analyst's id (its page is under AI workforce). */
export const ANALYST = "d3.opportunity_analyst";

export const SUGGESTION_STATUS: Record<SuggestionStatus, { label: string; tone: Tone }> = {
  requested: { label: "Asked", tone: "info" },
  analysing: { label: "Being analysed", tone: "info" },
  answered: { label: "Answered", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
};

/** Requests the agent is still working on: the page refreshes while there are any. */
export const OPEN: readonly SuggestionStatus[] = ["requested", "analysing"];

export const CANDIDATE_STATUS: Record<Candidate["status"], { label: string; tone: Tone }> = {
  pending: { label: "Waiting for a person", tone: "warning" },
  accepted: { label: "Accepted", tone: "success" },
  rejected: { label: "Rejected", tone: "neutral" },
};

/** "2 candidates, 1 waiting for a person", or why there are none. */
export function candidateSummary(s: Pick<Suggestion, "status" | "candidates">): string {
  if (s.status !== "answered") return "";
  const total = s.candidates.length;
  if (total === 0) return "No candidates: the findings did not support any.";
  const waiting = s.candidates.filter((c) => c.status === "pending").length;
  const found = `${total} candidate${total === 1 ? "" : "s"}`;
  return waiting === 0 ? `${found}, all decided` : `${found}, ${waiting} waiting for a person`;
}

/** The title of a request: its focus, or what it was about when it had none. */
export function suggestionTitle(s: Pick<Suggestion, "focus">): string {
  return s.focus ? `Opportunities about ${s.focus}` : "Opportunities from all findings";
}
