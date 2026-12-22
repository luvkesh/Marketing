import "server-only";

import { createApiClient } from "@mos/api-client";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import {
  ACCOUNT_SLOTS,
  type Account,
  KEEP_SIGNED_OUT_SECONDS,
  REMEMBERED_ORGS,
  orgKey,
  remembers,
  accountCookie,
  accountForOrg,
  isSignedOut,
  orgOfPath,
  primaryAccount,
  samePerson,
  signInAgainPath,
  slotFor,
} from "./accounts";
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
  const choice = accountForOrg(accounts, org);
  if ("account" in choice) return { account: choice.account };
  if ("signIn" in choice) return { signIn: choice.signIn };
  if ("none" in choice) return { signIn: null };
  // Several accounts and none remembers this business: ask each (at most five, at once).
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
  const accounts = await readAccounts();
  const choice = slotFor(session, accounts);
  if ("full" in choice) throw new AccountsFull();
  const orgs =
    session.orgs ?? (await memberships(session))?.map(orgKey) ?? undefined;
  const stored: Session = { ...session, ...(orgs ? { orgs } : {}) };
  await writeSlot(choice.slot, stored);
  return stored;
}

/**
 * Stores a sign-in from "Add another account" and says where to go next, like Google's
 * switcher: into the added account's first business, or to the list of businesses and
 * accounts when it has none yet. When the provider signed in an account that is already
 * here (its own session, or Google picking the same login), nothing is added and the list
 * says so instead of returning as if it had worked. Throws AccountsFull like writeSession.
 */
export async function writeAddedSession(session: Session): Promise<string> {
  const again = (await readAccounts()).some((a) => !a.signedOut && samePerson(a, session));
  const businesses = session.orgs ? null : await memberships(session);
  await writeSession({ ...session, ...(businesses ? { orgs: businesses.map(orgKey) } : {}) });
  if (again) return "/o?notice=same_account";
  const first = businesses?.[0];
  return first ? `/o/${encodeURIComponent(first)}` : "/o?notice=account_added";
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
    return;
  }
  await writeSlot(slot, signedOutCopy(account));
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

/** Signs every account out of this browser. */
export async function clearSession(): Promise<void> {
  const jar = await cookies();
  for (const slot of ACCOUNT_SLOTS) jar.delete(accountCookie(slot));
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
