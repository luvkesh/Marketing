/**
 * The item a link's #fragment names, marked so the page can highlight it (W2-14). The browser's
 * `:target` is set only on a full load: Next's client navigation scrolls to the item but leaves
 * `:target` unset, so the pages also style `data-hashed="true"`.
 */
export const HASHED = "data-hashed";

type Doc = {
  getElementById(id: string): { setAttribute(n: string, v: string): void } | null;
  querySelectorAll(selector: string): ArrayLike<{ removeAttribute(n: string): void }>;
};

/** Marks the element the hash names (and no other); false when there is none. */
export function markHashed(doc: Doc, hash: string): boolean {
  const old = doc.querySelectorAll(`[${HASHED}]`);
  for (let i = 0; i < old.length; i++) old[i]?.removeAttribute(HASHED);
  let id = hash.replace(/^#/, "");
  try {
    id = decodeURIComponent(id);
  } catch {
    // A malformed escape: use it as written.
  }
  if (!id) return false;
  const found = doc.getElementById(id);
  if (!found) return false;
  found.setAttribute(HASHED, "true");
  return true;
}
