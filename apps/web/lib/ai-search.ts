import type { Schemas } from "@mos/api-client";

type Count = { status: string; value?: string | null; reason?: string | null };
/** The part of a tally the page reads. */
export interface Tally {
  provider: string | null;
  asked: number;
  answered: Count;
  named: Count;
  cited: Count;
}
type SuggestionKind = Schemas["AiSearchSuggestionOut"]["kind"];

/** What each kind of suggestion is called on its card. */
export const SUGGESTION_TITLE: Record<SuggestionKind, string> = {
  make_page: "Add a page that answers this",
  improve_page: "Make your page answer this sooner",
  get_listed: "Get mentioned where the answers come from",
  fix_cited_page: "Fix a page the assistants read",
};

/**
 * A tally in words. Counts are of sampled answers; an assistant that gave no answer says
 * so, and is never shown as "named in 0".
 */
export function heard(t: Tally): string {
  if (t.named.status !== "ok" || t.answered.status !== "ok") {
    return t.asked > 0 ? "No answers yet" : "Not asked";
  }
  const n = Number(t.answered.value);
  return `Named you in ${t.named.value} of ${t.answered.value} sampled answer${n === 1 ? "" : "s"}`;
}

/** Only http(s) addresses become links: a source's address comes from outside. */
export function outsideLink(url: string): boolean {
  try {
    const protocol = new URL(url).protocol;
    return protocol === "https:" || protocol === "http:";
  } catch {
    return false;
  }
}

/** Named and answered counts of a tally as numbers; null when the assistant gave no answer. */
/** `cited` is null when it cannot be known (no website on record, bug t2-8): never 0. */
export function counts(t: Tally): { named: number; answered: number; cited: number | null } | null {
  if (t.named.status !== "ok" || t.answered.status !== "ok") return null;
  const answered = Number(t.answered.value);
  if (!Number.isFinite(answered) || answered <= 0) return null;
  return { named: Number(t.named.value), answered, cited: t.cited.status === "ok" ? Number(t.cited.value) : null };
}

/** The sites the sampled answers were built from, most used first: one count per answer. */
export function topSources(
  answers: readonly { sources: readonly { domain: string; own: boolean }[] }[],
  limit = 6,
): { domain: string; own: boolean; answers: number }[] {
  const seen = new Map<string, { domain: string; own: boolean; answers: number }>();
  for (const answer of answers) {
    const domains = new Map(answer.sources.map((s) => [s.domain, s.own]));
    for (const [domain, own] of domains) {
      const row = seen.get(domain) ?? { domain, own, answers: 0 };
      row.answers += 1;
      seen.set(domain, row);
    }
  }
  return [...seen.values()].sort((a, b) => b.answers - a.answers || a.domain.localeCompare(b.domain)).slice(0, limit);
}

const COUNTRIES = new Intl.DisplayNames(["en-IN"], { type: "region" });

/** "IN" → "India"; a code the browser does not know stays as it is. */
export function countryName(code: string): string {
  const upper = code.trim().toUpperCase();
  if (!/^[A-Z]{2}$/.test(upper)) return code;
  try {
    const name = COUNTRIES.of(upper);
    // ICU names the user-assigned ZZ "Unknown Region"; the code says more than that.
    return name && name !== "Unknown Region" ? name : upper;
  } catch {
    return upper;
  }
}
