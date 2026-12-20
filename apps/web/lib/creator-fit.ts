/** A creator's fit badge (rule creator-fit@1, worked out by the API). */

const PARTS = ["topics", "engagement", "country"] as const;

/**
 * "Fit 80 of 100", or, when some parts could not be compared, how many of the 100 points
 * were checked: one part scored in full must not read as a perfect fit.
 */
export function fitLabel(score: number, detail: Record<string, unknown>): string {
  let known = 0;
  for (const key of PARTS) {
    const part = detail[key] as { points?: number | null; of?: number } | undefined;
    if (part && part.points !== null && part.points !== undefined) known += part.of ?? 0;
  }
  return known > 0 && known < 100
    ? `Fit ${score} of 100 (only ${known} of 100 points could be checked)`
    : `Fit ${score} of 100`;
}
