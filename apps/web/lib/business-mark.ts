/** How many colours `mos-business-mark` has (packages/ui css/app.css, data-hue 0 to 7). */
export const MARK_HUES = 8;

/** A business's colour, the same every time: a small hash of its id. */
export function markHue(id: string): number {
  let hash = 0;
  for (const char of id) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  return hash % MARK_HUES;
}
