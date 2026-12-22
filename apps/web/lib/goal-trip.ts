/**
 * The trip from the Studio's "Make something" box to Goals and back (t3 round two): the box
 * needs a goal before it can make a post, so its notice links to Goals with the way back, and
 * the words typed so far ride along in the address (no browser storage), cut short to keep the
 * address small.
 */
export const TRIP_WORDS_MAX = 300;

/** The Goals page's address, with the Studio box (and the words typed in it) to come back to. */
export function goalsTrip(brandBase: string, words: string): string {
  const kept = words.trim().slice(0, TRIP_WORDS_MAX);
  const studio = `${brandBase}/studio${kept ? `?words=${encodeURIComponent(kept)}` : ""}#make-a-post`;
  return `${brandBase}/objectives?back=${encodeURIComponent(studio)}`;
}

/** The way back from Goals: only this brand's Studio, never another site or another brand. */
export function studioBack(brandBase: string, back: string | string[] | undefined): string | null {
  const value = Array.isArray(back) ? back[0] : back;
  if (!value) return null;
  // Starting with this brand's own path keeps it on this site; a backslash, space or control
  // character could still bend it elsewhere, so those are refused (as lib/session.ts does).
  if (value.includes("\\") || /[\u0000-\u0020\u007f]/.test(value)) return null;
  const studio = `${brandBase}/studio`;
  return value === studio || value.startsWith(`${studio}?`) || value.startsWith(`${studio}#`) ? value : null;
}

/** The words brought back to the Studio box, as typed (cut to the same length). */
export function tripWords(words: string | string[] | undefined): string {
  const value = Array.isArray(words) ? words[0] : words;
  return (value ?? "").slice(0, TRIP_WORDS_MAX);
}
