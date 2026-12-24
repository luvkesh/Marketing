const ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const PAIR = /^([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/i;

/** Where the digest's link to one request leads, or null when the link is cut off or malformed. */
export function approvalTarget(org: string, brand: string, approval: string): string | null {
  if (![org, brand, approval].every((id) => ID.test(id))) return null;
  return `/o/${org}/b/${brand}/approvals/${approval}`;
}

/** Where a WhatsApp digest's button (`/a?to=<org>.<brand>`) leads, or null when malformed. */
export function approvalListTarget(to: string | null | undefined): string | null {
  const found = PAIR.exec(to ?? "");
  if (!found) return null;
  return `/o/${found[1]}/b/${found[2]}/approvals`;
}

/**
 * A sign-in that came from a digest's short link goes straight to the page it leads to.
 * Landing on the short link itself would leave its address in the bar after the sign-in's
 * redirect, and the page's buttons would then post to the short link, which only redirects.
 * Any other path is returned as it is.
 */
export function resolveShortLink(path: string): string {
  const url = new URL(path, "http://local");
  const one = /^\/a\/([^/]+)\/([^/]+)\/([^/]+)\/?$/.exec(url.pathname);
  if (one) return approvalTarget(one[1]!, one[2]!, one[3]!) ?? path;
  if (url.pathname === "/a" || url.pathname === "/a/") return approvalListTarget(url.searchParams.get("to")) ?? path;
  return path;
}
