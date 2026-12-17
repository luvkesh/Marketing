/**
 * UI localization (backlog 9.4.1): message catalogues and formatting by locale.
 *
 * English (India) is the source; Hindi comes next. A page that is localized takes every
 * word it shows from a catalogue through `translator` (the `mos-i18n/no-literal-text` lint
 * rule holds it to that), and formats numbers, money and dates with the helpers here, so
 * INR amounts and counts use Indian digit grouping (1,23,456) in both languages.
 */
import { formatMinor } from "@/lib/money";

import { en, type MessageKey } from "./en";
import { hi } from "./hi";

export const LOCALES = ["en-IN", "hi-IN"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "en-IN";

const CATALOGUES: Record<Locale, Record<MessageKey, string>> = { "en-IN": en, "hi-IN": hi };

export type Values = Record<string, string | number>;

/** Fill `{name}` placeholders; a missing value is left visible rather than guessed. */
export function fill(template: string, values: Values = {}): string {
  return template.replace(/\{(\w+)\}/g, (match, name: string) =>
    name in values ? String(values[name]) : match,
  );
}

export function translator(locale: Locale): (key: MessageKey, values?: Values) => string {
  const catalogue = CATALOGUES[locale];
  return (key, values) => fill(catalogue[key] ?? en[key], values);
}

/** A supported locale from a language tag such as "hi", "hi-IN" or "en-GB". */
export function asLocale(tag: string | null | undefined): Locale | null {
  const language = tag?.trim().toLowerCase().split(/[-_]/)[0];
  if (language === "hi") return "hi-IN";
  if (language === "en") return "en-IN";
  return null;
}

/** The best supported locale for an Accept-Language header (RFC 9110 §12.5.4), by weight. */
export function negotiate(acceptLanguage: string | null | undefined): Locale {
  const ranked = (acceptLanguage ?? "")
    .split(",")
    .map((part, index) => {
      const [tag, ...params] = part.trim().split(";");
      const q = params.map((p) => /^\s*q=([0-9.]+)\s*$/.exec(p)?.[1]).find(Boolean);
      return { tag, weight: q === undefined ? 1 : Number(q), index };
    })
    .filter((x) => x.tag && x.weight > 0)
    .sort((a, b) => b.weight - a.weight || a.index - b.index);
  for (const { tag } of ranked) {
    const locale = asLocale(tag);
    if (locale) return locale;
  }
  return DEFAULT_LOCALE;
}

/** Whole numbers and counts with the locale's grouping (en-IN and hi-IN: 12,34,567). */
export function formatNumber(value: number, locale: Locale): string {
  return new Intl.NumberFormat(locale, { numberingSystem: "latn" }).format(value);
}

/** Money in minor units (never floats), grouped for the locale. */
export function formatMoney(minor: number, currency: string, locale: Locale): string {
  return formatMinor(minor, currency, `${locale}-u-nu-latn`);
}

/** A day in the given time zone, e.g. "17 Dec 2026" / "17 दिस॰ 2026". */
export function formatDay(when: Date, locale: Locale, timeZone: string): string {
  return new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeZone, numberingSystem: "latn" }).format(when);
}

export type { MessageKey };
