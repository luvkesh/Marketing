/**
 * UI localization (backlog 9.4.1): message catalogues and formatting by locale.
 *
 * English (India) is the source; Hindi comes next. A page that is localized takes every
 * word it shows from a catalogue through `translator` (the `mos-i18n/no-literal-text` lint
 * rule holds it to that), and formats numbers, money and dates with the helpers here, so
 * INR amounts and counts use Indian digit grouping (1,23,456) in both languages.
 */
import { CURRENCY_LIST } from "@mos/ui/currencies";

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

/**
 * The brand pages whose own words are all translated (the rest are still English). Their
 * content takes the person's language; every other page's content is marked English, so a
 * screen reader reads it with an English voice and the browser does not offer to translate it
 * "from Hindi". The menu and the top bar are always in the person's language.
 */
export const TRANSLATED_PAGES: ReadonlySet<string> = new Set(["preferences"]);

/** The language of a brand page's own content (the part inside the frame). */
export function pageLang(segment: string | undefined, locale: Locale): Locale {
  return segment !== undefined && TRANSLATED_PAGES.has(segment) ? locale : DEFAULT_LOCALE;
}

/**
 * The document's language for a first load of `path`. Only a brand's pages have words in the
 * person's language (the menu and the top bar); the landing page, sign-in, the business list
 * and setup outside a brand are English.
 */
export function documentLang(path: string, locale: Locale): Locale {
  return /^\/o\/[^/]+\/b\/[^/]+(\/|$)/.test(path) ? locale : DEFAULT_LOCALE;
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

const ROLE_KEYS: Record<string, MessageKey> = {
  owner: "role.owner",
  admin: "role.admin",
  marketer: "role.marketer",
  approver: "role.approver",
  analyst: "role.analyst",
  viewer: "role.viewer",
};

/**
 * A member's role in the person's language: a built-in role's name from the catalogue, or
 * the business's own role's name as the business wrote it.
 */
export function roleName(role: string, customName: string | null | undefined, t: (key: MessageKey) => string): string {
  if (role === "custom") return customName ?? t("role.custom");
  const key = ROLE_KEYS[role];
  return key ? t(key) : role;
}

/**
 * Every currency's name in the locale ("भारतीय रुपया"), by code, for the currency picker;
 * none for English, whose names the list already holds.
 */
export function currencyNames(locale: Locale): Record<string, string> | undefined {
  if (locale === DEFAULT_LOCALE) return undefined;
  const names = new Intl.DisplayNames([locale], { type: "currency", fallback: "none" });
  const out: Record<string, string> = {};
  for (const { code } of CURRENCY_LIST) {
    const name = names.of(code);
    if (name && name !== code) out[code] = name;
  }
  return out;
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
