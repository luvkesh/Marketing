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
