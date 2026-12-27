/**
 * Numbered pages for a long list (speed hunt 3): the API gives one page (`limit`, `offset`)
 * and a total, and the page says "Products 51 to 100 of 2,000." with links either side, as
 * Campaigns and Contacts do. A list is never cut without saying so.
 */
import { count } from "./numbers";

/** The page number from the address (`?page=3`); anything odd is the first page. */
export function pageNumber(raw: string | string[] | undefined): number {
  const value = Array.isArray(raw) ? raw[0] : raw;
  return value && /^\d{1,5}$/.test(value) ? Math.max(1, Number(value)) : 1;
}

/** The `offset` the API is asked for on a page. */
export const offsetOf = (page: number, perPage: number): number => (Math.max(1, page) - 1) * perPage;

export interface PageOf {
  /** The page shown, at most the last one. */
  page: number;
  /** "Products 51 to 100 of 2,000.", or "" when everything fits on one page. */
  line: string;
  previous: number | null;
  next: number | null;
}

/**
 * Where a page sits in the list. `shown` is how many rows the API gave for it; a page past
 * the end (`?page=99` of 3) says nothing and links back to the last page. With no total
 * (`null`: the API does not count that list), a full page links to the next one.
 */
export function pageOf(total: number | null, page: number, perPage: number, shown: number, noun: string): PageOf {
  if (total === null) {
    const full = shown >= perPage;
    if (shown === 0) return { page, line: "", previous: page > 1 ? page - 1 : null, next: null };
    const from = offsetOf(page, perPage) + 1;
    const line = full || page > 1 ? `${noun} ${count(from)} to ${count(from + shown - 1)}.` : "";
    return { page, line, previous: page > 1 ? page - 1 : null, next: full ? page + 1 : null };
  }
  const last = Math.max(1, Math.ceil(total / perPage));
  if (shown === 0) return { page, line: "", previous: page > 1 ? Math.min(page - 1, last) : null, next: null };
  const from = offsetOf(page, perPage) + 1;
  const to = from + shown - 1;
  const line = total > perPage || page > 1 ? `${noun} ${count(from)} to ${count(to)} of ${count(total)}.` : "";
  return { page, line, previous: page > 1 ? page - 1 : null, next: to < total ? page + 1 : null };
}

/** The list's address with these query values (empty ones left out) and the page, from 2. */
export function pageHref(path: string, query: Readonly<Record<string, string | undefined>>, page = 1): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) if (value) search.set(key, value);
  if (page > 1) search.set("page", String(page));
  const s = search.toString();
  return `${path}${s ? `?${s}` : ""}`;
}
