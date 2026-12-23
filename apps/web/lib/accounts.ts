import { SESSION_COOKIE, type Session } from "./session";

/**
 * Several accounts signed in at once in one browser, like Google's account switcher.
 *
 * Each account has its own sealed cookie (`mos_session`, `mos_session_1` … `mos_session_4`),
 * so five provider tokens never have to fit in one 4 KB cookie. Which account a page uses
 * follows from its address: `/o/<org>/…` is opened with the account that is a member of
 * that business, so two tabs can show two businesses of two accounts side by side. The
 * organizations each account belongs to are remembered in its cookie and checked again
 * with the API whenever no remembered account fits.
 */
export const MAX_ACCOUNTS = 5;

/** A cookie is kept this long after its token ends, so the account shows as signed out. */
export const KEEP_SIGNED_OUT_SECONDS = 30 * 24 * 3600;

/**
 * At most this many business ids are remembered per account, so five cookies stay small. An
 * account with more businesses still opens the others: the API is asked when none fits.
 */
export const REMEMBERED_ORGS = 20;

/**
 * How a business is remembered in a cookie: the first 12 hex digits of its id (48 bits), so
 * twenty of them cost about 300 bytes. A clash would only send one page to the API with
 * the wrong account, which answers 404; the API is always the judge of membership.
 */
export function orgKey(org: string): string {
  return org.replace(/-/g, "").slice(0, 12).toLowerCase();
}

export function remembers(
  account: Pick<Session, "orgs">,
  org: string,
): boolean {
  return account.orgs?.includes(orgKey(org)) ?? false;
}

/** Treated as ended this many seconds early, so a page never starts with a dying token. */
export const EXPIRY_MARGIN_SECONDS = 30;

export interface Account extends Session {
  /** Which cookie holds it: 0 to MAX_ACCOUNTS - 1. */
  slot: number;
  /** The token has ended: the person has to sign in again to use this account. */
  signedOut: boolean;
}

export function accountCookie(slot: number): string {
  if (!Number.isInteger(slot) || slot < 0 || slot >= MAX_ACCOUNTS)
    throw new Error(`no account slot ${slot}`);
  return slot === 0 ? SESSION_COOKIE : `${SESSION_COOKIE}_${slot}`;
}

export const ACCOUNT_SLOTS: readonly number[] = Array.from(
  { length: MAX_ACCOUNTS },
  (_, i) => i,
);

export function isSignedOut(
  session: Session,
  now = Date.now() / 1000,
): boolean {
  return session.expiresAt <= now + EXPIRY_MARGIN_SECONDS;
}

/**
 * The business an address belongs to: `/o/<org>` and everything under it, and the short
 * approval links `/a/<org>/…`. (An invitation's `/invitations/<org>/…` is not: the person is
 * not a member yet.)
 */
export function orgOfPath(path: string | null | undefined): string | null {
  const match = /^\/[oa]\/([^/?#]+)/.exec(path ?? "");
  const org = match?.[1];
  if (!org) return null;
  try {
    return decodeURIComponent(org);
  } catch {
    return null;
  }
}

/** The same person: the provider's subject when both have one, else the email. */
export function samePerson(
  a: Pick<Session, "subject" | "email">,
  b: Pick<Session, "subject" | "email">,
): boolean {
  if (a.subject && b.subject) return a.subject === b.subject;
  return a.email !== "" && a.email.toLowerCase() === b.email.toLowerCase();
}

export type SlotChoice = { slot: number } | { full: true };

/**
 * Where a fresh sign-in goes: over the same person's cookie, else the first free one, else
 * over the account that has been signed out longest. With every account still signed in,
 * there is no room.
 */
export function slotFor(
  incoming: Pick<Session, "subject" | "email">,
  accounts: readonly Account[],
): SlotChoice {
  const same = accounts.find((a) => samePerson(a, incoming));
  if (same) return { slot: same.slot };
  const used = new Set(accounts.map((a) => a.slot));
  const free = ACCOUNT_SLOTS.find((slot) => !used.has(slot));
  if (free !== undefined) return { slot: free };
  const stale = accounts
    .filter((a) => a.signedOut)
    .sort((a, b) => a.expiresAt - b.expiresAt)[0];
  return stale ? { slot: stale.slot } : { full: true };
}

/** Whether another account can be added without replacing a signed-in one. */
export function canAddAccount(accounts: readonly Account[]): boolean {
  return accounts.filter((a) => !a.signedOut).length < MAX_ACCOUNTS;
}

/** The account pages without a business in their address use: the first signed-in one. */
export function primaryAccount(accounts: readonly Account[]): Account | null {
  return (
    [...accounts].sort((a, b) => a.slot - b.slot).find((a) => !a.signedOut) ??
    null
  );
}

export type AccountPick =
  | { account: Account }
  /** Only a signed-out account belongs to the business: sign that one in again. */
  | { signIn: Account }
  /** No remembered account fits: ask the API (see `memberOf`). */
  | { unknown: true }
  | { none: true };

/** Which account opens a business, from what the cookies remember. */
export function accountForOrg(
  accounts: readonly Account[],
  org: string,
): AccountPick {
  const ordered = [...accounts].sort((a, b) => a.slot - b.slot);
  const live = ordered.filter((a) => !a.signedOut);
  const remembered = live.find((a) => remembers(a, org));
  if (remembered) return { account: remembered };
  const stale = ordered.find((a) => a.signedOut && remembers(a, org));
  if (stale) return { signIn: stale };
  if (live.length === 0) return { none: true };
  // One account: let the API decide, as before (it answers 404 outside its businesses).
  const only = live.length === 1 ? live[0] : undefined;
  if (only) return { account: only };
  return { unknown: true };
}

/** The sign-in address for an account that has to sign in again. */
export function signInAgainPath(
  returnTo: string,
  account?: Pick<Account, "email"> | null,
): string {
  const query = new URLSearchParams({ returnTo });
  if (account?.email) query.set("hint", account.email);
  return `/auth/login?${query.toString()}`;
}

/** The part of an account the businesses page needs to choose its screen. */
export interface DirectoryShape {
  signedOut: boolean;
  /** Null when the API could not list them just now (missing is not zero). */
  businesses: readonly unknown[] | null;
}

/**
 * Which screen the businesses page shows. "first" (the welcome form for a brand-new person) only
 * when every listing really came back empty; when a listing could not be read and nothing else
 * lists a business, "unreadable" asks them to try again, so nobody creates a second copy of a
 * business they already have just because the API was briefly away.
 */
export function directoryView(directory: readonly DirectoryShape[]): "first" | "list" | "unreadable" {
  const live = directory.filter((a) => !a.signedOut);
  const anyListed = live.some((a) => (a.businesses?.length ?? 0) > 0);
  if (!anyListed && live.some((a) => a.businesses === null)) return "unreadable";
  if (directory.length <= 1 && !anyListed) return "first";
  return "list";
}
