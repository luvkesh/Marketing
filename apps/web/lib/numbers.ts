/**
 * Plain counts ("1,00,000 contacts") grouped the way the business's country writes them.
 *
 * The country is the organization's (lib/countries.ts). `api()` reads it once for each
 * request to a page of an organization and keeps the locale here for that request (React's
 * `cache`), so the many small helpers that put a count into a sentence need no extra
 * argument. Outside a server request (unit tests, a client component) there is nothing
 * kept and counts use India's grouping, as they always did.
 */
import { cache } from "react";

import { DEFAULT_COUNTRY, numberLocale } from "./countries";

const kept = cache((): { locale: string } => ({ locale: numberLocale(DEFAULT_COUNTRY) }));

/** Called by `api()` with the organization's country. */
export function setCountryForNumbers(country: string): void {
  kept().locale = numberLocale(country);
}

/** The locale counts are grouped in for this request. */
export const countLocale = (): string => kept().locale;

/** 100000 → "1,00,000" in India, "100,000" elsewhere. */
export const count = (n: number): string => n.toLocaleString(countLocale());

/** 1 → "1 order", 3 → "3 orders"; the plural is the word plus "s" unless given. */
export const countOf = (n: number, one: string, many = `${one}s`): string => `${count(n)} ${n === 1 ? one : many}`;
