import { SESSION_COOKIE, type Session } from "./session";

import { withAccount } from "./account-links";

export { ACCOUNT_PARAM, withAccount } from "./account-links";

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

/**
 * Which account opens a business, from what the cookies remember. `chosen` is the account
 * the person picked for this business (a link naming it, see `ACTING_COOKIE`): it wins while
 * it is signed in, so a business two accounts share opens as the one asked for.
 */
export function accountForOrg(
  accounts: readonly Account[],
  org: string,
  chosen?: number | null,
): AccountPick {
  const ordered = [...accounts].sort((a, b) => a.slot - b.slot);
  const live = ordered.filter((a) => !a.signedOut);
  const picked = chosen == null ? undefined : live.find((a) => a.slot === chosen);
  if (picked) return { account: picked };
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

/**
 * The account chosen per business, when two signed-in accounts are members of it: pairs of
 * `<last 8 hex digits of the business id>.<slot>` joined by `_` (characters cookies keep
 * as they are), newest first. A link names the account with `?account=<slot>` (see
 * `withAccount`); the proxy turns that into this cookie and drops it from the address. It
 * also remembers a business found by asking the API, so that is asked once, not on every
 * request. At most `ACTING_ORGS` pairs (about 110 bytes), so the cookie header stays small.
 * A clash of two businesses' keys only opens a page with the wrong account, which the API
 * answers with 404 and the not-found page corrects (lib/auth.ts `accessHelp`).
 */
export const ACTING_COOKIE = "mos.acct";
export const ACTING_ORGS = 10;

/**
 * The last 8 hex digits: ids are UUIDv7, whose first digits are the time they were made
 * (businesses made within days of each other share them), while the last ones are random.
 */
export function actingKey(org: string): string {
  return org.replace(/-/g, "").slice(-8).toLowerCase();
}

export function parseActing(value: string | null | undefined): Map<string, number> {
  const out = new Map<string, number>();
  for (const part of (value ?? "").split("_")) {
    const match = /^([0-9a-f]{8})\.([0-9])$/.exec(part.trim());
    if (!match?.[1] || match[2] === undefined) continue;
    const slot = Number(match[2]);
    if (slot < MAX_ACCOUNTS && !out.has(match[1])) out.set(match[1], slot);
  }
  return out;
}

/** The account chosen for `org`, or null. */
export function actingSlot(value: string | null | undefined, org: string): number | null {
  return parseActing(value).get(actingKey(org)) ?? null;
}

/** The cookie's value with `org` acting as `slot` (null forgets the choice). */
export function withActing(value: string | null | undefined, org: string, slot: number | null): string {
  const key = actingKey(org);
  const pairs = [...parseActing(value)].filter(([k]) => k !== key);
  if (slot !== null) pairs.unshift([key, slot]);
  return formatActing(pairs.slice(0, ACTING_ORGS));
}

export function formatActing(pairs: readonly (readonly [string, number])[]): string {
  return pairs.map(([k, s]) => `${k}.${s}`).join("_");
}

/** A valid slot from a link's `?account=`, else null. */
export function parseSlot(value: string | null | undefined): number | null {
  if (!value || !/^[0-9]$/.test(value)) return null;
  const slot = Number(value);
  return slot < MAX_ACCOUNTS ? slot : null;
}


/** Where "Add another account" lands (lib/auth.ts `writeAddedSession` says when). */
export function addedLanding({
  again,
  slot,
  businesses,
  remembered = null,
  returnTo,
}: {
  again: boolean;
  slot: number;
  /** The added account's businesses from the API, or null when not asked or not known. */
  businesses: readonly string[] | null;
  /** The keys its session already remembered (when `businesses` was not asked). */
  remembered?: readonly string[] | null;
  returnTo: string;
}): string {
  const org = orgOfPath(returnTo);
  const bare = returnTo === "/o" || returnTo.startsWith("/o?") || returnTo.startsWith("/o#");
  if (!org && !bare && returnTo !== "/") return returnTo;
  if (again) return "/o?notice=same_account";
  const member = (id: string) =>
    businesses ? businesses.includes(id) : (remembered ?? []).includes(orgKey(id));
  if (org && member(org)) return withAccount(returnTo, slot);
  const first = businesses?.[0];
  return first
    ? withAccount(`/o/${encodeURIComponent(first)}`, slot)
    : "/o?notice=account_added";
}
