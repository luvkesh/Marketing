/**
 * Words typed in the Studio box before going to set a first goal travel to the Goals page
 * and back in the address (?words=), never in the browser's storage.
 */

/** The most words carried to the Goals page and back. */
export const KEPT_MAX = 1500;

/** What came back in ?words=, cut to KEPT_MAX. */
export function keptWords(raw: string | string[] | undefined): string {
  return ((Array.isArray(raw) ? raw[0] : raw) ?? "").trim().slice(0, KEPT_MAX);
}

/** A link that carries what was typed (nothing typed: the plain link). */
export function withWords(href: string, words: string): string {
  const kept = keptWords(words);
  return kept ? `${href}?words=${encodeURIComponent(kept)}` : href;
}

/** The Goals page link from the Studio box. */
export const goalsLink = withWords;
