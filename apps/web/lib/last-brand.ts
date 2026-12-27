/**
 * The brand a person used last in each business, so opening a business returns to it (not
 * to whichever brand comes first by name), also after visiting another business. One cookie
 * holds `<org>.<brand>` pairs joined by `_` (characters cookies keep as they are), newest
 * first, each id cut to its last 8 hex digits (the random part of a UUIDv7; its first digits
 * are the time it was made), so eight businesses cost about 150 bytes
 * (the five sign-in cookies leave little room in the request headers, lib/accounts.ts). A
 * clash only opens another brand first. An older cookie holding one whole brand id still
 * works for that brand.
 */
export const LAST_BRAND_COOKIE = "mos.brand";
/** Businesses remembered; the oldest is dropped. */
export const LAST_BRANDS = 8;

function key(id: string): string {
  return id.replace(/-/g, "").slice(-8).toLowerCase();
}

function pairs(value: string | null | undefined): [string, string][] {
  const out: [string, string][] = [];
  for (const part of (value ?? "").split("_")) {
    const match = /^([0-9a-f]{8})\.([0-9a-f]{8})$/.exec(part.trim());
    if (match?.[1] && match[2] && !out.some(([org]) => org === match[1])) out.push([match[1], match[2]]);
  }
  return out;
}

/** The cookie's value after `brand` was opened in `org`. */
export function rememberBrand(value: string | null | undefined, org: string, brand: string): string {
  const orgKey = key(org);
  return [[orgKey, key(brand)] as [string, string], ...pairs(value).filter(([o]) => o !== orgKey)]
    .slice(0, LAST_BRANDS)
    .map(([o, b]) => `${o}.${b}`)
    .join("_");
}

/** The brand to open in `org`: the one used last there, else the first active one. */
export function openingBrand<T extends { id: string; status: string }>(
  brands: readonly T[],
  remembered: string | undefined,
  // Required: the cookie holds one pair per business, so it is read only for a given
  // business (a call without it once missed every remembered brand, r4-05).
  org: string,
): T | undefined {
  const usable = (b: T) => b.status === "active";
  const brandKey = pairs(remembered).find(([o]) => o === key(org))?.[1];
  const last = brandKey
    ? brands.find((b) => key(b.id) === brandKey && usable(b))
    : remembered
      ? brands.find((b) => b.id === remembered && usable(b))
      : undefined;
  return last ?? brands.find(usable) ?? brands[0];
}

/** Of `orgs` (full ids), the one used last, if the cookie remembers any of them. */
export function lastBusiness(value: string | null | undefined, orgs: readonly string[]): string | undefined {
  for (const [org] of pairs(value)) {
    const found = orgs.find((o) => key(o) === org);
    if (found) return found;
  }
  return undefined;
}

/**
 * The page to keep when switching business or brand: a plain top-level page name such as
 * "calendar" (never an id or a path), else Home.
 */
export function samePage(segment: string | undefined | null): string {
  return segment && /^[a-z][a-z-]{0,39}$/.test(segment) ? segment : "home";
}
