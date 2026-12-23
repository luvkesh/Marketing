/**
 * Formatting for numbers that leave the API in the MetricValue envelope. Values arrive as
 * decimal strings and are formatted with Intl's exact string support, never via floats.
 */
import { exponent, moneyLocale } from "./money";
import { countLocale } from "./numbers";

export type Classification = "measured" | "calculated" | "estimated" | "forecast" | "proxy" | "unavailable";

const fractionDigits = (value: string): number => {
  const dot = value.indexOf(".");
  return dot === -1 ? 0 : value.length - dot - 1;
};

const decimalOk = (value: string): boolean => /^-?\d+(\.\d+)?$/.test(value);

function plain(value: string, locale: string): string {
  const digits = fractionDigits(value);
  return new Intl.NumberFormat(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(
    value as unknown as number,
  );
}

/** A KPI value in its unit: "4.25%", "₹12.40", "3.10×", "1,20,000". */
export function formatMetric(value: string, unit: string, currency: string | null, locale?: string): string {
  if (!decimalOk(value)) return value;
  if (unit === "currency" && currency) {
    const digits = fractionDigits(value);
    // An amount is grouped its currency's way (lib/money.ts moneyLocale).
    return new Intl.NumberFormat(locale ?? moneyLocale(currency), {
      style: "currency",
      currency,
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    }).format(value as unknown as number);
  }
  const n = plain(value, locale ?? countLocale());
  if (unit === "percent") return `${n}%`;
  if (unit === "ratio") return `${n}×`;
  if (unit === "days") return `${n} ${value === "1" ? "day" : "days"}`;
  if (unit === "milliseconds") return `${n} ms`;
  return n;
}

/**
 * An unusual day's value and its usual range, every number with the same decimals: a
 * bound clamped to "0" reads "₹0.00 to ₹28.81", not "₹0 to ₹28.81". An amount keeps at
 * least its currency's decimals ("¥0 to ¥1,200", "KWD 0.000 to KWD 1.250"). Only pads.
 */
export function usualLine(u: {
  value: string;
  expected_low: string;
  expected_high: string;
  unit: string;
  currency?: string | null;
}): string {
  const all = [u.value, u.expected_low, u.expected_high];
  const currency = u.unit === "currency" && u.currency ? u.currency : null;
  const digits = Math.max(currency ? exponent(currency) : 0, ...all.filter(decimalOk).map(fractionDigits));
  const show = (v: string) => formatMetric(withDecimals(v, digits) ?? v, u.unit, currency);
  return `${show(u.value)}, usually ${show(u.expected_low)} to ${show(u.expected_high)}`;
}

/**
 * A stored value padded back to the KPI's decimals: stored numbers drop trailing zeros
 * ("1.7"), while a freshly calculated one keeps them ("1.70"). Only pads, never rounds.
 */
export function withDecimals(value: string | null, decimals: number | undefined): string | null {
  if (value === null || decimals === undefined || !decimalOk(value)) return value;
  const digits = fractionDigits(value);
  if (digits >= decimals) return value;
  return `${digits ? value : `${value}.`}${"0".repeat(decimals - digits)}`;
}

/**
 * A stored target without the zeros the database pads it with: "2.500000" → "2.5",
 * "900.000000" → "900". Text only, so no digit is ever rounded.
 */
export function withoutPadding(value: string): string {
  if (!/^-?\d+\.\d+$/.test(value)) return value;
  return value.replace(/\.?0+$/, "");
}

/** Integer minor units as a decimal string in major units: "129950" INR → "1299.50". */
export function minorToMajor(minor: string, currency: string): string {
  const match = /^(-?)(\d+)(?:\.0+)?$/.exec(minor);
  if (!match) return minor;
  const [, sign, whole] = match;
  const digits = exponent(currency);
  if (digits === 0) return `${sign}${whole}`;
  const padded = whole!.padStart(digits + 1, "0");
  return `${sign}${padded.slice(0, -digits)}.${padded.slice(-digits)}`;
}

/** A raw input or observation: money inputs are minor units of `currency`. */
export function formatInput(value: string | null, unit: string, currency: string | null, locale?: string): string {
  if (value === null) return "missing";
  if (unit === "currency") {
    return currency ? formatMetric(minorToMajor(value, currency), "currency", currency, locale) : `${value} (minor units)`;
  }
  return formatMetric(value, unit === "percent" || unit === "ratio" ? "count" : unit, null, locale);
}

/** Plain words for each classification; `lib/glossary.ts` keeps the platform's term. */
export const CLASSIFICATION_LABELS: Record<Classification, string> = {
  measured: "Measured",
  calculated: "Calculated",
  estimated: "Estimate",
  forecast: "Forecast",
  proxy: "Stand-in",
  unavailable: "Unavailable",
};

/**
 * UI_UX_DESIGN_SYSTEM.md §5: how each classification is drawn. `chip` is the classification
 * whose plain-word chip (with the platform's term on hover) follows the value.
 */
export function treatment(classification: string): {
  className: string;
  chip?: "estimated" | "forecast" | "proxy";
  title: string;
} {
  switch (classification) {
    case "measured":
      return { className: "", title: "Measured: reported by the platform or your own records" };
    case "calculated":
      return { className: "", title: "Calculated from measured numbers with a fixed formula" };
    case "estimated":
      return { className: "underline decoration-dotted underline-offset-4", chip: "estimated", title: "An estimate, not measured" };
    case "forecast":
      return { className: "italic", chip: "forecast", title: "A forecast: it has not happened yet" };
    case "proxy":
      return { className: "", chip: "proxy", title: "A stand-in for the number you asked for, not the number itself" };
    default:
      return { className: "text-fg-muted", title: "Unavailable" };
  }
}

/**
 * A stored calculation keeps `{observations, sums, context}` in `inputs`; the inspector
 * shows the summed inputs and the context the formula used.
 */
export function storedInputs(inputs: Record<string, unknown>): {
  sums: [string, string | null][];
  context: [string, string][];
} {
  const record = (v: unknown): Record<string, unknown> =>
    v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {};
  return {
    sums: Object.entries(record(inputs.sums)).map(([k, v]) => [k, v === null || v === undefined ? null : String(v)]),
    context: Object.entries(record(inputs.context)).map(([k, v]) => [k, String(v)]),
  };
}

/**
 * The KPIs whose registry unit is money (`unit: currency` in mos/measurement/kpis/*.yaml; a
 * test compares the two), so a target or value written for them is shown in a currency.
 */
export const CURRENCY_KPIS: ReadonlySet<string> = new Set([
  "ad_spend",
  "ai_cost",
  "cac",
  "contribution_after_ad_spend",
  "contribution_margin",
  "cost_per_approved_asset",
  "cpa",
  "cpc",
  "cpl",
  "cpm",
  "cpql",
  "first_party_attributed_revenue",
  "first_party_revenue",
  "platform_attributed_revenue",
]);
