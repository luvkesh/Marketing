import type { components } from "@mos/api-client";

export type PraiseQuote = components["schemas"]["PraiseQuoteOut"];
export type PraiseCandidate = components["schemas"]["PraiseCandidateOut"];
export type PraiseLook = PraiseQuote["style"];

/** The four looks of a praise picture, as the picture maker draws them. */
export const LOOKS: { value: PraiseLook; label: string }[] = [
  { value: "night", label: "Night (dark)" },
  { value: "paper", label: "Paper (light)" },
  { value: "sky", label: "Sky (blue)" },
  { value: "leaf", label: "Leaf (green)" },
];

export const NAME_STYLES: { value: PraiseQuote["name_style"]; label: string }[] = [
  { value: "first_initial", label: "First name and initial (Asha K.)" },
  { value: "full", label: "Full name" },
  { value: "anonymous", label: "No name" },
];

export const PERMISSION_HOW: { value: PraiseQuote["permission_how"]; label: string }[] = [
  { value: "review_reply", label: "In a reply under the review" },
  { value: "message", label: "In a message or email" },
  { value: "in_person", label: "In person or on a call" },
  { value: "other", label: "Another way" },
];

export const MAX_WORDS = 280;
export const MIN_WORDS = 12;

/**
 * Words to start the quote with: the whole review when it fits, else its first sentences up
 * to the limit (whole sentences, so nothing is cut mid-thought), else its first words.
 * The person can shorten them; the API checks they are the writer's own.
 */
export function startingWords(text: string): string {
  const words = text.replace(/\s+/g, " ").trim();
  if (words.length <= MAX_WORDS) return words;
  let out = "";
  for (const sentence of words.match(/[^.!?]+[.!?]+/g) ?? []) {
    const next = out ? `${out} ${sentence.trim()}` : sentence.trim();
    if (next.length > MAX_WORDS) break;
    out = next;
  }
  if (out.length >= MIN_WORDS) return out;
  const cut = words.slice(0, MAX_WORDS);
  return cut.slice(0, cut.lastIndexOf(" ")).trim();
}

/** "Dec 2026": a review's month, enough for a wall without dating anyone's visit. */
export function monthOf(iso: string, timeZone = "UTC"): string {
  return new Date(iso).toLocaleDateString("en-GB", { month: "short", year: "numeric", timeZone });
}

/** The numbers at the top of the page. */
export function praiseNumbers(quotes: PraiseQuote[], candidates: PraiseCandidate[], onWall: number) {
  const allowed = quotes.filter((q) => q.status === "allowed");
  return {
    onWall,
    pictures: allowed.filter((q) => q.picture_status === "ready").length,
    allowed: allowed.length,
    toAsk: candidates.length,
  };
}
