/**
 * Questions for the research agent (backlog 3.1.5): a person asks, the agent reads the brand's
 * sources and proposes findings, and each proposal becomes a finding only when a person
 * accepts it.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

export type Question = Schemas["ResearchQuestionOut"];
export type Proposal = Schemas["ResearchProposalOut"];
export type QuestionStatus = Question["status"];

/** The research agent's id (its page is under AI workforce). */
export const RESEARCHER = "d2.market_researcher";
/** The keyword analyst's id (backlog 3.1.6): it answers questions about one query report. */
export const KEYWORD_ANALYST = "d2.keyword_analyst";

export const AGENT_LABEL: Record<Question["agent_key"], string> = {
  "d2.market_researcher": "Research agent",
  "d2.keyword_analyst": "Keyword analyst",
};

export const INTENT_LABEL: Record<string, string> = {
  informational: "Informational",
  navigational: "Navigational",
  commercial: "Commercial",
  transactional: "Transactional",
};
/** How many sources a question may give the agent (mos.research.questions.MAX_SOURCES). */
export const MAX_SOURCES = 30;

export const QUESTION_STATUS: Record<QuestionStatus, { label: string; tone: Tone }> = {
  requested: { label: "Asked", tone: "info" },
  researching: { label: "Being researched", tone: "info" },
  answered: { label: "Answered", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
};

/** A question's badge: an answered one that proposed nothing says "No answer", not a green "Answered". */
export function questionStatus(q: Pick<Question, "status" | "proposals">): { label: string; tone: Tone } {
  if (q.status === "answered" && q.proposals.length === 0) return { label: "No answer", tone: "neutral" };
  return QUESTION_STATUS[q.status];
}

/** Questions the agent is still working on: the page refreshes while there are any. */
export const OPEN: readonly QuestionStatus[] = ["requested", "researching"];

export const PROPOSAL_STATUS: Record<Proposal["status"], { label: string; tone: Tone }> = {
  pending: { label: "Waiting for a person", tone: "warning" },
  accepted: { label: "Accepted", tone: "success" },
  rejected: { label: "Rejected", tone: "neutral" },
};

export const CONFIDENCE_LABEL: Record<NonNullable<Question["confidence"]>, string> = {
  low: "Low confidence",
  medium: "Medium confidence",
  high: "High confidence",
};

/** "2 findings proposed, 1 waiting for a person", or why there are none. */
export function proposalSummary(q: Pick<Question, "status" | "proposals">): string {
  if (q.status !== "answered") return "";
  const total = q.proposals.length;
  if (total === 0) return "No findings proposed: the sources did not answer the question.";
  const waiting = q.proposals.filter((p) => p.status === "pending").length;
  const found = `${total} finding${total === 1 ? "" : "s"} proposed`;
  return waiting === 0 ? `${found}, all decided` : `${found}, ${waiting} waiting for a person`;
}

/** The sources chosen on the form, or none (the API then uses the brand's most recent). */
export function chosenSources(form: FormData): string[] | null {
  const ids = [...new Set(form.getAll("source_ids").map(String).filter(Boolean))];
  return ids.length > 0 ? ids : null;
}
