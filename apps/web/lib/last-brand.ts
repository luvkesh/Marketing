/**
 * The brand a person used last in each business, so opening a business returns to it (not
 * to whichever brand comes first by name), and the business they used last, so a returning
 * visit opens it. One cookie holds `orgkey:brandid` pairs, the latest first, at most
 * REMEMBERED_BRANDS of them (an org key is the first 12 hex digits of its id, as in
 * lib/accounts.ts, so the cookie stays small). Brand ids are unique, so a remembered brand
 * that is no longer there is simply not found and the first active brand opens instead.
 * An older cookie that holds one bare brand id still works for the business it belongs to.
 */
export const LAST_BRAND_COOKIE = "mos.brand";

export const REMEMBERED_BRANDS = 10;

export interface LastBrand {
  /** orgKey() of the business; "" for an older cookie's bare brand id. */
  org: string;
  brand: string;
}

/** Same as orgKey() in lib/accounts.ts (not imported: that module pulls in the session sealing). */
function orgKey(org: string): string {
  return org.replace(/-/g, "").slice(0, 12).toLowerCase();
}

const PART = /^[0-9a-zA-Z-]{1,64}$/;

/** The cookie's pairs, latest first; anything malformed is skipped. */
export function parseLastBrands(value: string | undefined | null): LastBrand[] {
  if (!value) return [];
  let text = value;
  try {
    text = decodeURIComponent(value);
  } catch {
    return [];
  }
  const out: LastBrand[] = [];
  for (const entry of text.split(",")) {
    const [a = "", b, ...rest] = entry.split(":");
    if (rest.length) continue;
    if (b === undefined) {
      if (PART.test(a)) out.push({ org: "", brand: a });
    } else if (PART.test(a) && PART.test(b)) {
      out.push({ org: a.toLowerCase(), brand: b });
    }
  }
  return out;
}

/** The cookie's value after working in `brand` of `org`: that pair first, the rest after. */
export function rememberBrand(value: string | undefined | null, org: string, brand: string): string {
  const key = orgKey(org);
  const kept = parseLastBrands(value).filter((e) => e.org !== "" && e.org !== key);
  return [{ org: key, brand }, ...kept]
    .slice(0, REMEMBERED_BRANDS)
    .map((e) => `${e.org}:${e.brand}`)
    .join(",");
}

/** The brand remembered for `org`, if any. */
export function rememberedBrand(value: string | undefined | null, org: string): string | undefined {
  const key = orgKey(org);
  const all = parseLastBrands(value);
  return (all.find((e) => e.org === key) ?? all.find((e) => e.org === ""))?.brand;
}

/** Of `orgs` (full ids), the one used last, if the cookie remembers any of them. */
export function lastBusiness(value: string | undefined | null, orgs: readonly string[]): string | undefined {
  for (const entry of parseLastBrands(value)) {
    if (!entry.org) continue;
    const found = orgs.find((o) => orgKey(o) === entry.org);
    if (found) return found;
  }
  return undefined;
}

export function openingBrand<T extends { id: string; status: string }>(
  brands: readonly T[],
  remembered: string | undefined,
): T | undefined {
  const last = remembered ? brands.find((b) => b.id === remembered && b.status === "active") : undefined;
  return last ?? brands.find((b) => b.status === "active") ?? brands[0];
}

/**
 * The top-level page to keep when switching brand or business ("competitors" from
 * `/o/x/b/y/competitors/abc`): only a plain page name, never an id or a query. The setup
 * steps and unknown names fall back to Home.
 */
export function samePage(segment: string | undefined | null): string {
  return segment && /^[a-z][a-z-]{0,39}$/.test(segment) ? segment : "home";
}
