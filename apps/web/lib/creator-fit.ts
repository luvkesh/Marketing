/** A creator's fit badge (rule creator-fit@1, worked out by the API). */

const PARTS = ["topics", "engagement", "country"] as const;

/**
 * "Fit 80 of 100" when every part was compared. When some parts could not be compared, the
 * badge gives the points the parts got out of the points that could be checked, and how many
 * of the 100 could not, so it adds up to "Why this fit" and one part scored in full never
 * reads as a perfect fit ("Fit 30 of 30 checked (70 of 100 points could not be checked)").
 * The API's ``fit_score`` (rescaled to the checked parts) stays as it is for sorting.
 */
export function fitLabel(score: number, detail: Record<string, unknown>): string {
  let known = 0;
  let got = 0;
  for (const key of PARTS) {
    const part = detail[key] as { points?: number | null; of?: number } | undefined;
    if (part && typeof part.points === "number") {
      known += part.of ?? 0;
      got += part.points;
    }
  }
  return known > 0 && known < 100
    ? `Fit ${got} of ${known} checked (${100 - known} of 100 points could not be checked)`
    : `Fit ${score} of 100`;
}

/**
 * The fit as a short pill and, when some parts could not be compared, a plain note beside
 * it: "Fit 55 of 80" and "20 of 100 points could not be checked". The pill gives the points
 * the parts got out of the points that could be checked, so it adds up to "Why this fit".
 */
export function fitBadge(score: number, detail: Record<string, unknown>): { label: string; note: string | null } {
  let known = 0;
  let got = 0;
  for (const key of PARTS) {
    const part = detail[key] as { points?: number | null; of?: number } | undefined;
    if (part && typeof part.points === "number") {
      known += part.of ?? 0;
      got += part.points;
    }
  }
  if (known > 0 && known < 100) return { label: `Fit ${got} of ${known}`, note: `${100 - known} of 100 points could not be checked` };
  return { label: `Fit ${score} of 100`, note: null };
}
