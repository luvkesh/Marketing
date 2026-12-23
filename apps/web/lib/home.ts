/**
 * The brand's home (UI_UX_DESIGN_SYSTEM.md §7, in plain words): what needs the person,
 * whether the AI is on, how the goals stand and what the AI did lately. These helpers
 * only decide what to show; every number comes from the API in its MetricValue envelope.
 */
import type { Tone } from "@mos/ui";

import { domainOf, type SetupProgress, type StepKey } from "./onboarding";
import { todayIn } from "./when";

/**
 * The guided setup's own count (lib/onboarding.ts is the one list of setup steps), so Home and
 * the setup say the same thing: how many of its steps are done, and the first one left.
 */
export interface GuidedSetup {
  done: number;
  total: number;
  left: number;
  /** The first step not done, in the setup's order; null once every step is done. */
  next: Exclude<StepKey, "done"> | null;
  /** At least one step was really done (a step that is not needed does not count). */
  started: boolean;
}

/** Home's view of `setupProgress`: the same counts the setup page shows. */
export function guidedSetup(progress: SetupProgress): GuidedSetup {
  return {
    done: progress.total - progress.left,
    total: progress.total,
    left: progress.left,
    next: progress.next === "done" ? null : progress.next,
    started: progress.started,
  };
}

/** Home's header line: how much of the guided setup is left, or a welcome once it is done. */
export function setupSummary(setup: GuidedSetup, planning = false): string {
  if (setup.left === 0) return "Good to see you. Here's what needs you today, and how your marketing is doing.";
  // Once the AI team has started planning, the steps left help it; they no longer stand before
  // it (round-two bug t1-10).
  if (planning) {
    return `Your AI team is already planning for you. ${setup.left} of ${setup.total} setup steps left would help it plan better.`;
  }
  if (!setup.started) {
    return `${setup.total} short setup steps, then your AI team can start planning for you.`;
  }
  return `${setup.left} of ${setup.total} setup steps left. Pick up where you left off whenever you like.`;
}

/**
 * One more thing that helps the AI plan well, after the guided setup: these are not setup steps
 * and are not counted with them.
 */
export interface NextThing {
  key: string;
  label: string;
  /** The platform's or marketer's name for it, when the plain label differs. */
  term?: { term: string; explanation: string };
  done: boolean;
  /** Begun but not finished, so its button says Continue rather than Start. */
  started: boolean;
  detail: string;
  /** The brand page where it is done. */
  segment: string;
}

interface NextThingsInput {
  profile: { content: { business_category?: string | null } } | null;
  guidelines: { confirmed: readonly unknown[]; missing_sections: readonly unknown[]; pending_proposals: readonly unknown[] };
  objectives: readonly { missing: readonly unknown[] }[];
  weights: { version: number | null };
  readyDocuments: number;
  confirmedFacts: number;
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** What helps the AI plan for a brand, in the order to do them. */
export function nextThings(input: NextThingsInput): NextThing[] {
  const { profile, guidelines, objectives, weights } = input;
  const incomplete = objectives.filter((o) => o.missing.length > 0).length;
  const sections = guidelines.confirmed.length + guidelines.missing_sections.length;
  const proposals = guidelines.pending_proposals.length;
  // The same rule as the guided setup's "Your business" step: a website or an Instagram page
  // alone does not make a company profile.
  const profileDone = Boolean(profile?.content.business_category);
  return [
    {
      key: "profile",
      label: "Company profile",
      done: profileDone,
      started: profile !== null,
      detail: profileDone ? "Saved" : profile ? "Say what kind of business it is" : "Not started",
      segment: "company",
    },
    {
      key: "guidelines",
      label: "Brand guidelines",
      done: guidelines.missing_sections.length === 0,
      started: guidelines.confirmed.length > 0 || proposals > 0,
      detail: `${guidelines.confirmed.length} of ${sections} sections confirmed${
        proposals ? `, ${count(proposals, "AI suggestion", "AI suggestions")} waiting` : ""
      }`,
      segment: "guidelines",
    },
    {
      key: "goals",
      label: "Targets for your goals",
      term: {
        term: "Objectives and KPI targets",
        explanation: "What the business wants, and the numbers that show it is getting there.",
      },
      done: objectives.length > 0 && incomplete === 0,
      started: objectives.length > 0,
      detail:
        objectives.length === 0
          ? "No goals yet"
          : incomplete
            ? `${count(objectives.length, "goal", "goals")}, ${incomplete} still without a target or limit`
            : `${count(objectives.length, "goal", "goals")}, each with a target`,
      segment: "objectives",
    },
    {
      key: "weights",
      label: "Which goals matter most",
      term: { term: "Objective weights", explanation: "How the AI splits its effort between your goals." },
      done: weights.version !== null,
      started: false,
      detail: weights.version !== null ? "Saved" : "Not set",
      segment: "objectives",
    },
    {
      key: "knowledge",
      label: "What the AI knows about you",
      term: { term: "Knowledge base", explanation: "Documents and facts the AI may quote, and nothing else." },
      done: input.readyDocuments > 0,
      started: input.confirmedFacts > 0,
      detail: `${count(input.readyDocuments, "document", "documents")} it can search, ${count(
        input.confirmedFacts,
        "confirmed fact",
        "confirmed facts",
      )}`,
      segment: "knowledge",
    },
  ];
}

/** Statements waiting for this person's yes: what Home, the top bar and Approvals list. */
export function waitingStatements<C extends { status: string; you_may_decide: boolean; you_may_self_approve?: boolean }>(
  claims: readonly C[],
): C[] {
  // Only statements this person may decide: one they wrote, changed or sent only when they
  // may approve it themselves, being the only approver (rule 12, ADR-030).
  return claims.filter((c) => c.status === "pending_approval" && (c.you_may_decide || c.you_may_self_approve === true));
}

/** What waits for a person: approvals of what the AI or a teammate asked to do, statements
 * sent for approval (a separate review on the Approved statements page), Studio drafts
 * waiting for their review (lib/studio-review.ts, already only those they may decide) and
 * website changes in review they may approve. */
export function waitingCounts(
  approvals: readonly unknown[] | null,
  claims: readonly { status: string; you_may_decide: boolean; you_may_self_approve?: boolean }[] | null,
  drafts: readonly unknown[] | null = [],
  changes: readonly unknown[] | null = [],
): { approvals: number | null; statements: number | null; drafts: number | null; changes: number | null; total: number } {
  const statements = claims ? waitingStatements(claims).length : null;
  return {
    approvals: approvals ? approvals.length : null,
    statements,
    drafts: drafts ? drafts.length : null,
    // Website changes in review this person may approve (W2-12): decided on their own page.
    changes: changes ? changes.length : null,
    total: (approvals?.length ?? 0) + (statements ?? 0) + (drafts?.length ?? 0) + (changes?.length ?? 0),
  };
}

/**
 * The "Waiting for you" tile's line when nothing waits for an approval or a review. It says
 * "All clear" only when the "Needs attention" list is empty too: a post to put up by hand, a
 * failed publication or an expired sign-in waits for a person as well (t3 round two).
 */
export function quietWaitingLine(attention: number): string {
  if (attention === 0) return "All clear. Nothing needs you right now.";
  return `Nothing to approve. ${attention === 1 ? "1 thing below needs" : `${attention} things below need`} a look.`;
}

/**
 * Whether Home offers "Make your first post": only to someone who can make posts, for a brand
 * with no post anywhere yet (no brief in the Studio, nothing scheduled or published). A list
 * that could not be read is not taken as empty, so the offer never shows on a guess.
 */
export function firstPostDue(input: {
  canCreate: boolean;
  briefs: readonly unknown[] | null;
  publications: readonly unknown[] | null;
}): boolean {
  if (!input.canCreate || input.briefs === null || input.publications === null) return false;
  return input.briefs.length === 0 && input.publications.length === 0;
}

/**
 * What Home's "Try again" after a failed website read reads: the website the business has now
 * (Your business), falling back to the failed read's address. Never the old address when the
 * person gave a new one, since reading a website also saves it as the business's website.
 * `changed` is true when that differs from the failed read, so the button can name it.
 */
export function retryWebsite(
  currentWebsite: string | null | undefined,
  lastReadDomain: string,
): { website: string; changed: boolean } {
  const current = currentWebsite?.trim() ? currentWebsite.trim() : null;
  if (!current) return { website: lastReadDomain, changed: false };
  const now = domainOf(current) ?? current;
  return { website: current, changed: now !== (domainOf(lastReadDomain) ?? lastReadDomain) };
}

/** How the controls decided something the AI asked to do. */
export const DECISION: Record<string, { label: string; tone: Tone }> = {
  allow: { label: "Went ahead", tone: "success" },
  needs_approval: { label: "Asked for approval", tone: "warning" },
  deny: { label: "Stopped", tone: "danger" },
};

/**
 * Reason codes under which a "deny" is not a stop but the autonomy level working as set:
 * at L1 the AI only suggests (mos.governance.gateway `advisory_only`), at L2 it only
 * prepares (`prepare_only`). The suggestion goes to a person; nothing failed.
 */
const PROPOSAL_CODES = new Set(["advisory_only", "prepare_only"]);

export const decisionOf = (
  decision: string,
  reasons: readonly { code: string }[] = [],
): { label: string; tone: Tone } => {
  if (decision === "deny" && reasons.length > 0 && reasons.every((r) => PROPOSAL_CODES.has(r.code))) {
    return { label: "Suggested to you", tone: "info" };
  }
  return DECISION[decision] ?? { label: decision.replaceAll("_", " "), tone: "neutral" };
};

/** The line under a request the controls did not let go ahead, in plain words. */
export function decisionNote(reasons: readonly { code: string; message: string }[]): string | null {
  const first = reasons[0];
  if (!first) return null;
  if (first.code === "advisory_only") return "Your autonomy setting lets the AI only suggest this. A person decides what to do with it.";
  if (first.code === "prepare_only") return "Your autonomy setting lets the AI only prepare this. A person starts it.";
  return first.message.charAt(0).toUpperCase() + first.message.slice(1);
}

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

/**
 * The Waiting tile's line under its number when website changes wait for the reader's review
 * (W2-12): "A website change waits for your review" when that is all, otherwise how many of
 * them are website changes.
 */
export function waitingNote(forYou: number, changes: number): string {
  if (changes === forYou) {
    return changes === 1 ? "A website change waits for your review" : `${changes} website changes wait for your review`;
  }
  return `${forYou === 1 ? "waits" : "wait"} for your yes, ${changes === 1 ? "1 of them a website change" : `${changes} of them website changes`}`;
}
