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

/** The person a digest's link was sent to (`?for=<user id>`), or null when it names none. */
export function linkRecipient(value: string | string[] | null | undefined): string | null {
  return typeof value === "string" && ID.test(value) ? value.toLowerCase() : null;
}

/** A signed-in account as the short link sees it: who it is and whether it is in the business. */
export interface LinkAccount {
  slot: number;
  email: string;
  /** The person's id from the API; null when the API could not say just now. */
  id: string | null;
  member: boolean;
}

export type LinkOpening =
  /** Open it as the account in `slot`: the one the link was sent to. */
  | { kind: "as"; slot: number }
  /** The person the link names is not signed in here: ask, rather than open it as someone else. */
  | { kind: "ask"; signIn: string; openAs: { slot: number; email: string } | null }
  /** As before the link named anyone: the account for the business, or a sign-in. */
  | { kind: "usual" };

/**
 * How a digest's link opens in a browser with these signed-in accounts (t4-1). A link that
 * names its recipient opens as that person when they are signed in here, whichever account
 * was used last in the business. When they are not, the page asks: sign in as them (added
 * beside the others, back to the request), or open it as a signed-in member, said by name.
 * A link without a recipient (every link sent before), no signed-in account, or an account
 * the API could not identify just now opens as it always did.
 */
export function linkOpening(accounts: readonly LinkAccount[], recipient: string | null, target: string): LinkOpening {
  if (!recipient || accounts.length === 0) return { kind: "usual" };
  const named = accounts.find((a) => a.id?.toLowerCase() === recipient);
  if (named) return { kind: "as", slot: named.slot };
  if (accounts.some((a) => a.id === null)) return { kind: "usual" };
  const member = accounts.find((a) => a.member);
  return {
    kind: "ask",
    signIn: `/auth/login?${new URLSearchParams({ add: "1", returnTo: target }).toString()}`,
    openAs: member ? { slot: member.slot, email: member.email } : null,
  };
}

/**
 * What the sign-in screen says when it was reached from a digest's link (t4-9), instead of
 * "Sign in, or create your account in a minute": a new account would not see the request.
 * Null for any other page.
 */
export function approvalSignInIntro(returnTo: string): string | null {
  const path = returnTo.split(/[?#]/)[0] ?? "";
  const uuid = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
  if (new RegExp(`^/o/${uuid}/b/${uuid}/approvals/${uuid}/?$`, "i").test(path))
    return "Sign in to see the request waiting for your approval. Use the account the email or message was sent to.";
  if (new RegExp(`^/o/${uuid}/b/${uuid}/approvals/?$`, "i").test(path))
    return "Sign in to see what waits for your approval. Use the account the email or message was sent to.";
  return null;
}
