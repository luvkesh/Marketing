/**
 * The brand a person used last, so opening a business returns to it (not to whichever brand
 * comes first by name). One cookie holds the brand id; brand ids are unique, so a brand of
 * another organization is simply not found and the first active brand opens instead.
 */
export const LAST_BRAND_COOKIE = "mos.brand";

export function openingBrand<T extends { id: string; status: string }>(
  brands: readonly T[],
  remembered: string | undefined,
): T | undefined {
  const last = remembered ? brands.find((b) => b.id === remembered && b.status === "active") : undefined;
  return last ?? brands.find((b) => b.status === "active") ?? brands[0];
}
