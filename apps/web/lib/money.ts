/**
 * Money as integer minor units with an ISO 4217 currency (ADR-010), mirroring
 * `mos.core.money`. Amounts are parsed as strings so no value ever passes through a float.
 */
// ISO 4217 minor-unit exponents that differ from 2, as mos.core.money._EXPONENTS.
const EXPONENTS: Record<string, number> = {
  BIF: 0,
  CLP: 0,
  DJF: 0,
  GNF: 0,
  ISK: 0,
  JPY: 0,
  KMF: 0,
  KRW: 0,
  PYG: 0,
  RWF: 0,
  UGX: 0,
  VND: 0,
  VUV: 0,
  XAF: 0,
  XOF: 0,
  XPF: 0,
  BHD: 3,
  IQD: 3,
  JOD: 3,
  KWD: 3,
  LYD: 3,
  OMR: 3,
  TND: 3,
};

export const exponent = (currency: string): number => EXPONENTS[currency.toUpperCase()] ?? 2;

/** "1,299.50" INR → 129950. Returns null for anything that is not an exact amount. */
// Commas only as digit grouping, Indian (1,00,000) or Western (100,000), as mos.core.money.
const GROUPED = /^[+-]?\d{1,3}(?:,\d{2})*,\d{3}(?:\.\d*)?$|^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d*)?$/;

/** What to tell a person whose amount was refused, as mos.core.money.DECIMAL_HINT. */
export const DECIMAL_HINT = "Use a point for cents, for example 1234.56.";

// "1.000" or "2.500": a thousand in much of Europe, one elsewhere. Refused unless the
// currency has three decimals, as mos.core.money.to_minor.
const THOUSANDS_OR_DECIMAL = /^[+-]?[1-9]\d{0,2}\.\d{3}$/;

/** True when an amount such as "1.000" could be read as a thousand or as one in this currency. */
export const ambiguousAmount = (amount: string, currency: string): boolean =>
  exponent(currency) < 3 && THOUSANDS_OR_DECIMAL.test(amount.trim());

export function toMinor(amount: string, currency: string): number | null {
  const trimmed = amount.trim();
  if (ambiguousAmount(trimmed, currency)) return null;
  // "1,0" or "1,2,3" is a typo, not ten or a hundred and twenty-three.
  if (trimmed.includes(",") && !GROUPED.test(trimmed)) return null;
  const cleaned = trimmed.replaceAll(",", "");
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(cleaned);
  if (!match) return null;
  const [, sign, whole, fraction = ""] = match;
  const digits = exponent(currency);
  const significant = fraction.replace(/0+$/, "");
  if (significant.length > digits) return null;
  const minor = BigInt(whole! + fraction.padEnd(digits, "0").slice(0, digits));
  if (minor > BigInt(Number.MAX_SAFE_INTEGER)) return null;
  return Number(sign === "-" ? -minor : minor);
}

/** 129950 INR → "1299.50": the exact amount without symbol or grouping, for form fields. */
export function minorToDecimal(minor: number, currency: string): string {
  const digits = exponent(currency);
  const raw = BigInt(Math.abs(minor)).toString().padStart(digits + 1, "0");
  const decimal = digits ? `${raw.slice(0, -digits)}.${raw.slice(-digits)}` : raw;
  return minor < 0 ? `-${decimal}` : decimal;
}

/** Currencies whose countries count in lakhs and crores (1,00,000). */
const LAKH_GROUPING = new Set(["INR", "NPR", "BDT", "PKR"]);

/**
 * The digit grouping an amount is written in follows its currency: ₹1,00,000 but $100,000.
 * A dollar amount grouped the Indian way reads as a mistake to the people who use dollars.
 */
export const moneyLocale = (currency: string): string => (LAKH_GROUPING.has(currency.toUpperCase()) ? "en-IN" : "en");

/** 129950 INR → "₹1,299.50", 10000000 USD → "$100,000.00": grouped the currency's way. */
export function formatMinor(minor: number, currency: string, locale = moneyLocale(currency)): string {
  const digits = exponent(currency);
  const negative = minor < 0;
  const raw = BigInt(Math.abs(minor)).toString().padStart(digits + 1, "0");
  const decimal = digits ? `${raw.slice(0, -digits)}.${raw.slice(-digits)}` : raw;
  const formatter = new Intl.NumberFormat(locale, {
    style: "currency",
    currency,
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  // Intl formats decimal strings exactly (no float conversion).
  return formatter.format(`${negative ? "-" : ""}${decimal}` as unknown as number);
}
