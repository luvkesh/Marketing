/** Map Grid's words and bands (backlog "Map Grid"). A square always says its position in words;
 * the colour only repeats it. */

export type Band = "top" | "mid" | "low" | "out" | "none";

export type Cell = {
  status: "waiting" | "ranked" | "failed";
  position: number | null;
  seen: number | null;
};

/** Which colour band a square is in: top 3, 4 to 10, further down, not in the list, not asked. */
export function band(cell: Cell): Band {
  if (cell.status !== "ranked") return "none";
  if (cell.position === null) return "out";
  if (cell.position <= 3) return "top";
  if (cell.position <= 10) return "mid";
  return "low";
}

/** What the square shows. */
export function short(cell: Cell): string {
  if (cell.status === "waiting") return "…";
  if (cell.status === "failed") return "–";
  if (cell.position === null) return `${cell.seen ?? 0}+`;
  return String(cell.position);
}

/** Where a point is, said the way a person would: "1.5 km north-east", "at your shop". */
export function where(northM: number, eastM: number): string {
  if (northM === 0 && eastM === 0) return "at your shop";
  const metres = Math.round(Math.hypot(northM, eastM));
  const far = metres >= 1000 ? `${(metres / 1000).toFixed(metres % 1000 === 0 ? 0 : 1)} km` : `${metres} m`;
  const ns = northM > 0 ? "north" : northM < 0 ? "south" : "";
  const ew = eastM > 0 ? "east" : eastM < 0 ? "west" : "";
  return `${far} ${[ns, ew].filter(Boolean).join("-")}`;
}

/** The whole sentence for a square, for its label and the panel. */
export function sentence(cell: Cell, northM: number, eastM: number): string {
  const place = where(northM, eastM);
  const at = place.charAt(0).toUpperCase() + place.slice(1);
  if (cell.status === "waiting") return `${at}: not checked yet`;
  if (cell.status === "failed") return `${at}: Google could not be asked`;
  if (cell.position === null) return `${at}: not in Google's first ${cell.seen ?? 0}`;
  return `${at}: number ${cell.position}`;
}

/** Why a check or a point failed, in plain words, from the stored reason code. */
export function failure(reason: string | null): string {
  const code = (reason ?? "").split(":")[0];
  if (code === "key_refused") return "Google refused the platform's Maps key. Check that Places API (New) is on and billing is set up.";
  if (code === "needs_key") return "The platform's Google Maps key is not set up yet.";
  if (code === "not_found") return "Google no longer has this place. Pick your business again.";
  if (code === "rate_limited" || code === "unavailable" || code === "network") return "Google was busy. Try again later.";
  if (code === "not_asked") return "The check ended before this point was asked.";
  return "Google did not answer.";
}

export const GRID_SIZES = [3, 5, 7, 9] as const;
export const SPACINGS = [250, 500, 1000, 2000, 5000] as const;

export function spacingLabel(m: number): string {
  return m >= 1000 ? `${m / 1000} km` : `${m} m`;
}
