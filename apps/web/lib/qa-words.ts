/**
 * The Quality checks panel in plain words: what a check's badge says, whether a review
 * really passed, who ran it and what the QA team's last run came to. The rules that decide a
 * review are in the API (mos.creative.qa, mos.creative.qa_team); this only says them.
 */
import type { components } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { CONTENT_CRITIC } from "./studio";

type Review = components["schemas"]["QaReviewOut"];
type Check = components["schemas"]["QaCheckOut"];
type TeamRun = components["schemas"]["QaTeamRunOut"];

/** The score the AI team's own work needs from the content critic (qa_team.STRICT_SCORE). */
export const STRICT_SCORE = 85;

/** The QA team's verdict on a version, in words: never the raw "pass, low confidence". */
const VERDICT: Record<string, string> = {
  pass: "Fits the brand",
  revise: "Needs changes",
  reject: "Turned down",
};

export function verdictWords(verdict: string, confidence?: string | null): string {
  const said = VERDICT[verdict] ?? "Reviewed";
  if (confidence === "low") return `${said} (not sure)`;
  if (confidence === "medium") return `${said} (fairly sure)`;
  return said;
}

/** How a content score reads: green only at the bar the AI team's work must reach. */
export function scoreTone(score: number): Tone {
  if (score >= STRICT_SCORE) return "success";
  if (score >= 75) return "warning";
  return "danger";
}

/**
 * Whether a content review said anything: a score of 0 with nothing that works and nothing
 * to fix is no review at all (missing is not zero), so it is not shown as a real score.
 */
export function scoreGiven(check: Pick<Check, "score" | "strengths" | "findings">): boolean {
  return check.score != null && !(check.score === 0 && !check.strengths?.length && !check.findings.length);
}

/** A check's badge: its result in words, in a tone that matches the words. */
export function checkBadge(check: Check): { label: string; tone: Tone } {
  if (check.applied === false) return { label: "Nothing to check", tone: "neutral" };
  if (check.check === CONTENT_CRITIC && check.score != null) {
    if (!scoreGiven(check)) return { label: "No score", tone: check.outcome === "passed" ? "neutral" : "danger" };
    return { label: `${check.score} / 100`, tone: scoreTone(check.score) };
  }
  if (check.verdict) return { label: verdictWords(check.verdict, check.confidence), tone: check.outcome === "passed" ? "success" : "danger" };
  return check.outcome === "passed" ? { label: "Passed", tone: "success" } : { label: "Did not pass", tone: "danger" };
}

/** What a failed AI review that named nothing to fix means, so the person knows what to do. */
export function failedWithoutFindings(check: Check): string | null {
  if (check.outcome !== "failed" || check.findings.length || !check.verdict) return null;
  if (check.check === CONTENT_CRITIC && check.score != null && check.verdict === "pass") {
    if (!scoreGiven(check)) return "The review gave no score and named nothing to fix. Ask the QA team again.";
    return `It scored ${check.score} out of 100, and your AI team's work needs ${STRICT_SCORE} to pass. The review named nothing in particular: make it clearer and stronger.`;
  }
  if (check.verdict === "reject") return "The review turned it down without saying why. Write it again from the brief.";
  return "The review asked for changes without naming them. Make it clearer and stronger, or ask the QA team again.";
}

/** The line under a content score: who it was strict with, and what a low score means here. */
export function scoreNote(check: Check, words: string): string {
  if (!scoreGiven(check)) return "The review gave no score.";
  if (check.strictness === "strict") return `${words} · held to a strict standard: your AI team made it`;
  if (check.outcome === "passed" && (check.score ?? 0) < STRICT_SCORE)
    return `${words} · your own work goes on to approval with this score; what the review says is advice`;
  return `${words} · a fair review of your own work`;
}

/** A review's badge. A content review that let a person's work through with a low score is
 * advice, not a pass; a review whose checks all had nothing to look at says so. */
export function reviewBadge(review: Review): { label: string; tone: Tone } {
  if (review.outcome === "failed") return { label: "Did not pass", tone: "danger" };
  const critic = review.checks.find((c) => c.check === CONTENT_CRITIC);
  if (critic && critic.score != null && (!scoreGiven(critic) || critic.score < STRICT_SCORE))
    return { label: "Advice only", tone: "warning" };
  if (review.checks.length && review.checks.every((c) => c.applied === false)) return { label: "Nothing to check", tone: "neutral" };
  return { label: "Passed", tone: "success" };
}

/**
 * Who ran a review. Rule checks run by themselves (when a version is sent on, or the QA team
 * reads it); the person whose step started them is named when the page knows their name.
 */
export function reviewBy(review: Review, names: Readonly<Record<string, string>> = {}): string {
  if (review.stage === "final") return "by your AI team";
  const name = review.requested_by_type === "user" && review.requested_by_id ? names[review.requested_by_id] : undefined;
  return name ? `run automatically for ${name}` : "run automatically";
}

/** The rule checks run again with exactly the same result add nothing: only the newest of a
 * run of identical ones stays in "Earlier reviews". Reviews come newest first. */
export function withoutRepeats<T extends Pick<Review, "stage" | "outcome" | "checks">>(reviews: readonly T[], current?: T): T[] {
  const same = (a: T, b: T) => a.stage === b.stage && a.outcome === b.outcome && JSON.stringify(a.checks) === JSON.stringify(b.checks);
  const out: T[] = [];
  let newer = current;
  for (const r of reviews) {
    if (r.stage !== "final" && newer && newer.stage !== "final" && same(r, newer)) continue;
    out.push(r);
    if (r.stage !== "final") newer = r;
  }
  return out;
}

/** What the QA team's last run came to, when it ended without reviewing. */
export function teamRunNote(run: Pick<TeamRun, "status" | "reason">): string | null {
  if (run.status === "requested" || run.status === "working") return null;
  const reason = run.reason ?? "";
  if (reason.startsWith("the checks found problems"))
    return "Your QA team did not review it: the rule checks found problems. Fix those first.";
  if (reason.startsWith("the version was decided on"))
    return "Your QA team stopped: the version was decided on before they finished.";
  if (run.status === "failed") return "Your QA team could not finish their last review. Ask them again.";
  return null;
}

/** The note a version gets when it goes back to draft because it did not pass its checks
 * ("Edit as a new version"); no reviewer wrote it, so it is not shown as a reviewer's note. */
export const FAILED_NOTE = "It did not pass the checks. A new version is being written with the changes.";

/** The note a version gets when "Fix it for me" takes it back to draft for the AI writer
 * (mos.creative.qa_team.fixes), and the words older versions carry for the same. */
export const FIX_NOTE = "Sent to the AI writer to fix what the checks found";
const FIX_NOTES = new Set([FIX_NOTE, "Fixing what the QA team found"]);

/** The note the AI writer's loop gives a version it sends back to its writer
 * (mos.creative.production, adaptation_production): the checks' problems after this prefix. */
const REVISE_PREFIX = "Revise: ";

/** The label of a version's decision note: only a person's note is a reviewer's note. */
export function decisionNoteLabel(note: string): string {
  if (note === FAILED_NOTE) return "Why it was replaced";
  if (FIX_NOTES.has(note)) return "Why it went back to draft";
  if (note.startsWith(REVISE_PREFIX)) return "What the checks asked to change";
  return "Reviewer's note";
}

/** The words of a decision note as shown after its label: without the writer loop's prefix. */
export function decisionNoteText(note: string): string {
  return note.startsWith(REVISE_PREFIX) ? note.slice(REVISE_PREFIX.length) : note;
}

/**
 * What a content score means, read with the review's outcome so the two never disagree: a
 * high score on a review that did not pass (a blocking finding, or the reviewer asked for
 * changes) is not "Ready to publish", and a low score that let a person's work through is not
 * "Needs work" next to "Passed".
 */
export function scoreWordsFor(check: Pick<Check, "score" | "outcome">): string {
  const score = check.score ?? 0;
  if (check.outcome === "failed") return score >= 75 ? "A good score, but it did not pass" : "Needs work";
  if (score >= 90) return "Ready to publish";
  if (score >= 75) return "Good, needs polish";
  return "Could be stronger";
}
