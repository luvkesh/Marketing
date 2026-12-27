/**
 * The day a business's week starts on, and its weekend, by its country: Sunday in the US,
 * Saturday in much of the Gulf, Monday in most places. Days are numbered as
 * `Date.getUTCDay()`: 0 is Sunday, 6 is Saturday.
 *
 * Read from the runtime's CLDR data (Intl.Locale week info) where it has it, else from a
 * small table. Worked out on the server once and handed to the views, so the server and
 * the browser always draw the same grid. India keeps Monday, as the calendar always had
 * (CLDR says Sunday, but Indian businesses plan Monday to Sunday).
 */
export interface WeekInfo {
  firstDay: number;
  weekend: readonly number[];
}

export const MONDAY_WEEK: WeekInfo = { firstDay: 1, weekend: [6, 0] };

/** Countries the app keeps on its own week, whatever the runtime says. */
const KEPT: Readonly<Record<string, WeekInfo>> = { IN: MONDAY_WEEK };

/** Where the runtime has no week info: Sunday or Saturday starts, from CLDR (2026). */
const SUNDAY = new Set(["US", "CA", "MX", "BR", "JP", "KR", "TW", "HK", "PH", "IL", "SA", "PK", "TH", "ZA", "ID"]);
const SATURDAY = new Set(["EG", "AF", "IR", "OM", "QA", "KW", "BH", "DZ", "IQ", "JO", "LY", "SD", "SY"]);
const FRI_SAT = new Set(["EG", "OM", "QA", "KW", "BH", "DZ", "IQ", "JO", "LY", "SD", "SY", "SA", "IL"]);

type WeekInfoLocale = Intl.Locale & {
  getWeekInfo?: () => { firstDay: number; weekend: number[] };
  weekInfo?: { firstDay: number; weekend: number[] };
};

/** CLDR's 1 (Monday) to 7 (Sunday) as getUTCDay's 0 (Sunday) to 6. */
const fromCldr = (d: number) => d % 7;

export function weekInfo(country: string | null | undefined): WeekInfo {
  const code = (country ?? "").trim().toUpperCase();
  if (!/^[A-Z]{2}$/.test(code)) return MONDAY_WEEK;
  const kept = KEPT[code];
  if (kept) return kept;
  try {
    const locale = new Intl.Locale(`und-${code}`) as WeekInfoLocale;
    const info = locale.getWeekInfo?.() ?? locale.weekInfo;
    if (info && Number.isInteger(info.firstDay) && info.firstDay >= 1 && info.firstDay <= 7) {
      const weekend = (info.weekend ?? []).filter((d) => Number.isInteger(d) && d >= 1 && d <= 7).map(fromCldr);
      return { firstDay: fromCldr(info.firstDay), weekend: weekend.length ? weekend : MONDAY_WEEK.weekend };
    }
  } catch {
    // No week info here: the table below.
  }
  const firstDay = SUNDAY.has(code) ? 0 : SATURDAY.has(code) ? 6 : 1;
  return { firstDay, weekend: FRI_SAT.has(code) ? [5, 6] : [6, 0] };
}

/** The seven weekdays in the order a week shows them, as getUTCDay numbers. */
export const weekOrder = (firstDay: number): number[] => Array.from({ length: 7 }, (_, i) => (firstDay + i) % 7);
