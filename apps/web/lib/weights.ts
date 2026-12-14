/**
 * Live preview of the objective split while sliders move. Mirrors the API's
 * largest-remainder rounding (mos.objectives.weights) in exact integer arithmetic, so the
 * preview always totals 100.0. The API's saved values remain the source of truth.
 */
export function previewPercentages(raw: Record<string, number>): Record<string, number> | null {
  const keys = Object.keys(raw);
  const total = keys.reduce((sum, k) => sum + (raw[k] ?? 0), 0);
  if (total <= 0) return null;
  const tenths: Record<string, number> = {};
  const remainders: { key: string; rem: number }[] = [];
  let used = 0;
  for (const key of keys) {
    const scaled = (raw[key] ?? 0) * 1000;
    tenths[key] = Math.floor(scaled / total);
    used += tenths[key];
    remainders.push({ key, rem: scaled % total });
  }
  remainders.sort((a, b) => b.rem - a.rem || (a.key < b.key ? 1 : a.key > b.key ? -1 : 0));
  for (const { key } of remainders.slice(0, 1000 - used)) tenths[key] = (tenths[key] ?? 0) + 1;
  return Object.fromEntries(keys.map((k) => [k, (tenths[k] ?? 0) / 10]));
}

/** A ranking preview with unsaved weights (the opportunity weights editor). */
export interface PreviewRow {
  id: string;
  label: string;
  /** The stored score, or null when there is none. */
  now: string | null;
  /** The score with the previewed weights, or null when there would be none. */
  then: string | null;
}

export interface PreviewState {
  rows?: PreviewRow[];
  error?: string;
}
