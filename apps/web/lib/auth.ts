import "server-only";

import { createApiClient } from "@mos/api-client";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import {
  ACCOUNT_PARAM,
  ACCOUNT_SLOTS,
  ACTING_COOKIE,
  type Account,
  actingSlot,
  KEEP_SIGNED_OUT_SECONDS,
  REMEMBERED_ORGS,
  orgKey,
  remembers,
  accountCookie,
  accountForOrg,
  addedLanding,
  formatActing,
  isSignedOut,
  orgOfPath,
  primaryAccount,
  parseActing,
  samePerson,
  signInAgainPath,
  slotFor,
  withAccount,
  withActing,
} from "./accounts";
import type { LinkAccount } from "./approval-links";
import { config } from "./config";
import { type Session, seal, unseal } from "./session";

/** Every account signed in on this browser, signed-out ones included, in slot order. */
export async function readAccounts(): Promise<Account[]> {
  const jar = await cookies();
  const secret = config().sessionSecret;
  const found = await Promise.all(
    ACCOUNT_SLOTS.map(async (slot) => {
      const name = accountCookie(slot);
      const session = await unseal<Session>(jar.get(name)?.value, secret, name);
      return session
        ? { ...session, slot, signedOut: isSignedOut(session) }
        : null;
    }),
  );
  return found.filter((a): a is Account => a !== null);
}

/** The businesses an account belongs to now, from the API; null when it cannot say. */
export async function memberships(account: Session): Promise<string[] | null> {
  try {
    const { data } = await createApiClient(
      config().apiUrl,
      account.accessToken,
    ).GET("/api/v1/me");
    return data ? data.memberships.map((m) => m.organization_id) : null;
  } catch {
    return null;
  }
}

/**
 * Every live account signed in here, with who it is and whether it is in `org` (for a
 * digest's link, lib/approval-links.ts `linkOpening`). `id` is null when the API could not
 * say just now.
 */
export async function linkAccounts(org: string): Promise<LinkAccount[]> {
  const live = (await readAccounts()).filter((a) => !a.signedOut);
  return Promise.all(
    live.map(async (account) => {
      try {
        const { data } = await createApiClient(config().apiUrl, account.accessToken).GET("/api/v1/me");
        return {
          slot: account.slot,
          email: account.email,
          id: data ? data.id : null,
          member: Boolean(data?.memberships.some((m) => m.organization_id === org)),
        };
      } catch {
        return { slot: account.slot, email: account.email, id: null, member: false };
      }
    }),
  );
}

/**
 * The account to act as. With `org`, the signed-in account that is a member of that
 * business (asking the API when no cookie remembers it); otherwise the first signed-in
 * account. Null when none fits.
 */
export async function readSession(
  org?: string | null,
): Promise<Account | null> {
  const picked = await pickAccount(org ?? null);
  return "account" in picked ? picked.account : null;
}

type Picked = { account: Account } | { signIn: Account | null };

async function pickAccount(org: string | null): Promise<Picked> {
  const accounts = await readAccounts();
  if (!org) {
    const primary = primaryAccount(accounts);
    return primary ? { account: primary } : { signIn: null };
  }
  const named = actingSlot((await cookies()).get(ACTING_COOKIE)?.value, org);
  const choice = accountForOrg(accounts, org, named);
  if ("account" in choice) return { account: choice.account };
  if ("signIn" in choice) return { signIn: choice.signIn };
  if ("none" in choice) return { signIn: null };
  // Several accounts and none remembers this business: ask each (at most five, at once).
  // The proxy remembers the answer for later requests (lib/acting-proxy.ts).
  const live = accounts.filter((a) => !a.signedOut);
  const answers = await Promise.all(live.map((a) => memberships(a)));
  const member = live.find((_, i) => answers[i]?.includes(org));
  // Nobody is a member: the first account opens it and the API answers 404, as before.
  const chosen = member ?? live[0];
  return chosen ? { account: chosen } : { signIn: null };
}

/** For pages: the account for the page's business, or a redirect to sign in and come back. */
export async function requireSession(returnTo: string): Promise<Account> {
  const picked = await pickAccount(orgOfPath(returnTo));
  if ("account" in picked) return picked.account;
  redirect(signInAgainPath(returnTo, picked.signIn));
}

export class AccountsFull extends Error {
  constructor() {
    super("Every account slot holds a signed-in account");
  }
}

async function writeSlot(slot: number, session: Session): Promise<void> {
  const cfg = config();
  const name = accountCookie(slot);
  // The cookie outlives the token, so the account is listed as signed out rather than gone.
  const keepUntil = Math.max(
    session.expiresAt,
    Math.floor(Date.now() / 1000) + KEEP_SIGNED_OUT_SECONDS,
  );
  // Only the first account keeps its ID token (for the provider's sign-out), so five accounts'
  // cookies stay well inside the browser's and the server's header limits.
  const { idToken, ...rest } = session;
  const stored: Session = {
    ...rest,
    ...(slot === 0 && idToken ? { idToken } : {}),
    ...(session.orgs ? { orgs: session.orgs.slice(0, REMEMBERED_ORGS) } : {}),
  };
  (await cookies()).set(
    name,
    await seal(stored, cfg.sessionSecret, name, keepUntil),
    {
      httpOnly: true,
      secure: cfg.webUrl.startsWith("https://"),
      sameSite: "lax",
      path: "/",
      expires: new Date(keepUntil * 1000),
    },
  );
}

/**
 * Stores a fresh sign-in: over the same person's account, else in a free slot. Remembers
 * the account's businesses. Throws AccountsFull when five other accounts are signed in.
 */
export async function writeSession(session: Session): Promise<Session> {
  return (await storeSession(session)).stored;
}

async function storeSession(session: Session): Promise<{ stored: Session; slot: number }> {
  const accounts = await readAccounts();
  const choice = slotFor(session, accounts);
  if ("full" in choice) throw new AccountsFull();
  const orgs =
    session.orgs ?? (await memberships(session))?.map(orgKey) ?? undefined;
  const stored: Session = { ...session, ...(orgs ? { orgs } : {}) };
  // Another person takes over this slot: the businesses chosen for the old one are not theirs.
  const before = accounts.find((a) => a.slot === choice.slot);
  if (before && !samePerson(before, session)) await forgetActing(choice.slot);
  await writeSlot(choice.slot, stored);
  return { stored, slot: choice.slot };
}

/**
 * Stores a sign-in from "Add another account" and says where to go next, like Google's
 * switcher. When the sign-in was asked for by a page outside the businesses (an invitation
 * for this account), back to it. When it was asked from a business the added account belongs
 * to, back to that page acting as the added account. Otherwise into the added account's first
 * business (as that account, even when another account here shares it), or to the list of
 * businesses and accounts when it has none yet. When the provider signed in an account that
 * is already here (its own session, or Google picking the same login), nothing is added and
 * the list says so instead of returning as if it had worked. Throws AccountsFull like
 * writeSession.
 */
export async function writeAddedSession(
  session: Session,
  returnTo = "/o",
): Promise<string> {
  const again = (await readAccounts()).some((a) => !a.signedOut && samePerson(a, session));
  const businesses = session.orgs ? null : await memberships(session);
  const { slot } = await storeSession({
    ...session,
    ...(businesses ? { orgs: businesses.map(orgKey) } : {}),
  });
  const landing = addedLanding({ again, slot, businesses, remembered: session.orgs ?? null, returnTo });
  // Chosen here rather than left to the proxy: the page a server action redirects to is
  // rendered in the action's own answer, without passing through the proxy.
  const org = orgOfPath(landing);
  const url = new URL(landing, "http://same.invalid");
  if (!org || !url.searchParams.has(ACCOUNT_PARAM)) return landing;
  const jar = await cookies();
  jar.set(ACTING_COOKIE, withActing(jar.get(ACTING_COOKIE)?.value, org, slot), actingCookieOptions());
  url.searchParams.delete(ACCOUNT_PARAM);
  return url.pathname + url.search + url.hash;
}

/** The stored part of an account (without its slot and signed-out flag). */
function toSession(account: Account, changes: Partial<Session> = {}): Session {
  return {
    accessToken: account.accessToken,
    expiresAt: account.expiresAt,
    email: account.email,
    ...(account.idToken ? { idToken: account.idToken } : {}),
    ...(account.subject ? { subject: account.subject } : {}),
    ...(account.orgs ? { orgs: account.orgs } : {}),
    ...(account.refreshToken ? { refreshToken: account.refreshToken } : {}),
    ...(account.workosSessionId ? { workosSessionId: account.workosSessionId } : {}),
    ...changes,
  };
}

/** Notes that the account acting for `returnTo` now belongs to `org` too (created or joined). */
export async function rememberOrg(
  session: Session,
  org: string,
): Promise<void> {
  const account = (await readAccounts()).find(
    (a) => a.accessToken === session.accessToken,
  );
  if (!account || remembers(account, org)) return;
  await writeSlot(
    account.slot,
    toSession(account, { orgs: [orgKey(org), ...(account.orgs ?? [])] }),
  );
}

/**
 * Signs one account out of this browser; the others stay signed in. Like Google's switcher,
 * the account stays listed as signed out (its email and which businesses it opens, never a
 * token), so its businesses offer "Sign in again" rather than "Page not found". "Sign out of
 * all accounts" forgets every one of them.
 */
export async function removeAccount(slot: number): Promise<void> {
  const account = (await readAccounts()).find((a) => a.slot === slot);
  if (!account) return;
  // Already signed out: "Remove" forgets it here altogether.
  if (account.signedOut) {
    (await cookies()).delete(accountCookie(slot));
    await forgetActing(slot);
    return;
  }
  await writeSlot(slot, signedOutCopy(account));
  await forgetActing(slot);
}

/** What is kept of an account signed out on purpose: no token that could still be used. */
export function signedOutCopy(account: Session): Session {
  return {
    accessToken: "",
    expiresAt: 0,
    email: account.email,
    ...(account.subject ? { subject: account.subject } : {}),
    ...(account.orgs ? { orgs: account.orgs } : {}),
  };
}

/** Forgets every business chosen to open as the account in `slot`. */
async function forgetActing(slot: number): Promise<void> {
  const jar = await cookies();
  const value = jar.get(ACTING_COOKIE)?.value;
  if (!value) return;
  const kept = [...parseActing(value)].filter(([, s]) => s !== slot);
  if (kept.length === 0) {
    jar.delete(ACTING_COOKIE);
    return;
  }
  jar.set(ACTING_COOKIE, formatActing(kept), actingCookieOptions());
}

export function actingCookieOptions() {
  return {
    httpOnly: true,
    secure: config().webUrl.startsWith("https://"),
    sameSite: "lax" as const,
    path: "/",
    maxAge: KEEP_SIGNED_OUT_SECONDS,
  };
}

/** Signs every account out of this browser. */
export async function clearSession(): Promise<void> {
  const jar = await cookies();
  for (const slot of ACCOUNT_SLOTS) jar.delete(accountCookie(slot));
  jar.delete(ACTING_COOKIE);
}

export type AccessHelp =
  /** Another signed-in account is a member of the address's business: open it as that one. */
  | { kind: "switch"; href: string; email: string }
  /** No account signed in here is a member of the address's business: sign in with another. */
  | { kind: "not_member"; email: string; href: string }
  /** The acting account is a member of the business, but not of this brand. */
  | { kind: "brand_lost"; org: string }
  | null;

/**
 * For a page that was not found: whether it is because the account acting here is no longer
 * a member (removed, or left) while another signed-in account is, or because the person no
 * longer has this brand. Asks the API only on a not-found page; null when neither applies
 * (the record is simply not there).
 */
export async function accessHelp(path: string): Promise<AccessHelp> {
  const org = orgOfPath(path);
  if (!org || !/^[0-9a-f-]{36}$/i.test(org)) return null;
  const accounts = (await readAccounts()).filter((a) => !a.signedOut);
  const acting = await readSession(org).catch(() => null);
  if (!acting) return null;
  const answers = await Promise.all(
    accounts.map((a) => (a.slot === acting.slot || accounts.length > 1 ? memberships(a) : null)),
  );
  const actingIndex = accounts.findIndex((a) => a.slot === acting.slot);
  const actingAnswer = actingIndex >= 0 ? answers[actingIndex] : null;
  if (actingAnswer && !actingAnswer.includes(org)) {
    const other = accounts.find((a, i) => a.slot !== acting.slot && answers[i]?.includes(org));
    if (other) return { kind: "switch", href: withAccount(path, other.slot), email: other.email };
    // No account here is in the business: offer to add the right one and come back (t4-2).
    return { kind: "not_member", email: acting.email, href: signInAgainPathAdding(path) };
  }
  if (!actingAnswer) return null;
  const brand = /^\/o\/[^/]+\/b\/([0-9a-f-]{36})(?:[/?#]|$)/i.exec(path)?.[1];
  if (!brand) return null;
  try {
    const { data } = await createApiClient(config().apiUrl, acting.accessToken).GET(
      "/api/v1/orgs/{org_id}/brands",
      { params: { path: { org_id: org } } },
    );
    return data && !data.some((b) => b.id === brand) ? { kind: "brand_lost", org } : null;
  } catch {
    return null;
  }
}

/** "Add another account", then back to `returnTo`. */
function signInAgainPathAdding(returnTo: string): string {
  return `/auth/login?${new URLSearchParams({ add: "1", returnTo }).toString()}`;
}

export interface AccountBusiness {
  id: string;
  name: string;
  role: string;
  /** The business's own role's name, when `role` is "custom". */
  roleName?: string | null;
  suspended: boolean;
}

export interface AccountEntry {
  slot: number;
  email: string;
  signedOut: boolean;
  /** Null when the account is signed out or the API could not list them just now. */
  businesses: AccountBusiness[] | null;
}

/** Every account on this browser with its businesses, for the switcher and the list page. */
export async function accountDirectory(): Promise<AccountEntry[]> {
  const accounts = await readAccounts();
  return Promise.all(
    accounts.map(async (account): Promise<AccountEntry> => {
      const base = {
        slot: account.slot,
        email: account.email,
        signedOut: account.signedOut,
      };
      if (account.signedOut) return { ...base, businesses: null };
      try {
        const { data } = await createApiClient(
          config().apiUrl,
          account.accessToken,
        ).GET("/api/v1/me");
        if (!data) return { ...base, businesses: null };
        return {
          ...base,
          email: data.email || account.email,
          businesses: data.memberships.map((m) => ({
            id: m.organization_id,
            name: m.organization_name,
            role: m.role,
            roleName: m.role_name ?? null,
            suspended: m.organization_status === "suspended",
          })),
        };
      } catch {
        return { ...base, businesses: null };
      }
    }),
  );
}
