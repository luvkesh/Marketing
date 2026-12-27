import { EncryptJWT, jwtDecrypt } from "jose";

import { resolveShortLink } from "./approval-links";

/**
 * Sealed cookies: A256GCM-encrypted JWTs keyed from MOS_SESSION_SECRET. Tampered,
 * expired or foreign cookies decrypt to null.
 */
export interface Session {
  accessToken: string;
  /** Epoch seconds. */
  expiresAt: number;
  email: string;
  idToken?: string;
  /** The own sign-in screens' sessions (WorkOS API): refreshed before the token ends. */
  refreshToken?: string;
  /** The WorkOS session, to sign out of it. */
  workosSessionId?: string;
  /** The provider's id for the person (`sub`), to tell accounts apart. */
  subject?: string;
  /** Businesses the account belonged to when last checked, as `orgKey`s (lib/accounts.ts). */
  orgs?: string[];
}

export interface LoginTransaction {
  state: string;
  nonce: string;
  codeVerifier: string;
  returnTo: string;
  /** An operator signing in to the platform admin area (its own audience and cookie). */
  admin?: boolean;
  /** A sign-in with Google, Apple, Microsoft or a company through the WorkOS API (own screens). */
  own?: boolean;
  /** Adding another account beside those already signed in (the provider asks again). */
  add?: boolean;
}

/** A platform sign-in under way: which brand and sign-in the provider's answer is for. */
export interface PlatformSignIn {
  org: string;
  brand: string;
  signInId: string;
  /** The brand page it was started from when not Connected accounts (the guided setup). */
  returnTo?: string;
}

export const SESSION_COOKIE = "mos_session";
/** The operator's admin-audience token, sent only to the platform admin area. */
export const ADMIN_SESSION_COOKIE = "mos_admin_session";
export const ADMIN_PATH = "/admin";
export const LOGIN_COOKIE = "mos_login";
/** An own-screens sign-in half done (a code or the authenticator app still to come). */
export const PENDING_SIGN_IN_COOKIE = "mos_signin_pending";
/** Sent only to the callback the provider returns the person to. */
export const PLATFORM_SIGN_IN_COOKIE = "mos_platform_sign_in";
export const PLATFORM_CALLBACK_PATH = "/integrations/callback";

async function key(secret: string, purpose: string): Promise<Uint8Array> {
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(`${purpose}:${secret}`),
  );
  return new Uint8Array(digest);
}

export async function seal<T extends object>(
  value: T,
  secret: string,
  purpose: string,
  expiresAt: number,
): Promise<string> {
  return new EncryptJWT({ v: value })
    .setProtectedHeader({ alg: "dir", enc: "A256GCM" })
    .setIssuedAt()
    .setExpirationTime(expiresAt)
    .setAudience(purpose)
    .encrypt(await key(secret, purpose));
}

export async function unseal<T>(
  token: string | undefined,
  secret: string,
  purpose: string,
): Promise<T | null> {
  if (!token) return null;
  try {
    const { payload } = await jwtDecrypt(token, await key(secret, purpose), { audience: purpose });
    return (payload.v as T) ?? null;
  } catch {
    return null;
  }
}

/** What is kept of an account signed out: no token that could still be used. */
export function signedOutCopy(account: Session): Session {
  return {
    accessToken: "",
    expiresAt: 0,
    email: account.email,
    ...(account.subject ? { subject: account.subject } : {}),
    ...(account.orgs ? { orgs: account.orgs } : {}),
  };
}

/**
 * The account cookie `value` (sealed for `name`) turned into its signed-out copy, kept for
 * `keepSeconds`, for when the sign-in ended without the person signing out (WorkOS refused
 * the refresh token): the account stays listed as signed out with "Sign in again" instead of
 * vanishing (r4-06). Null when the cookie cannot be read.
 */
export async function signedOutCookie(
  value: string | undefined,
  name: string,
  secret: string,
  keepSeconds: number,
  now = Math.floor(Date.now() / 1000),
): Promise<{ value: string; until: number } | null> {
  if (!secret) return null;
  const session = await unseal<Session>(value, secret, name);
  if (!session?.email) return null;
  const until = now + keepSeconds;
  return { value: await seal(signedOutCopy(session), secret, name, until), until };
}

/**
 * Only same-site relative paths, so a crafted returnTo cannot redirect off-site. Browsers
 * (and `new URL`) drop tabs and line breaks from an address, so "/\t/evil.example" would
 * become "//evil.example": any control character or space is refused too, and the result
 * must resolve to this site. A digest's short link (`/a/...`) becomes the page it leads to,
 * so the address after sign-in is the page's own and its buttons post to it.
 */
export function safeReturnTo(value: string | null | undefined): string {
  if (!value || !value.startsWith("/") || value.startsWith("//") || value.includes("\\")) {
    return "/o";
  }
  if (/[\u0000-\u0020\u007f]/.test(value)) return "/o";
  const base = "http://same.invalid";
  try {
    if (new URL(value, base).origin !== base) return "/o";
  } catch {
    return "/o";
  }
  return resolveShortLink(value);
}

/**
 * When an operator's admin session ends: at the token's expiry, or a minute before the
 * admin API stops accepting the sign-in's second factor, whichever comes first.
 */
export function adminExpiry(tokenExpiresAt: number, signedInAt: number, maxAgeSeconds: number): number {
  return Math.min(tokenExpiresAt, signedInAt + maxAgeSeconds - 60);
}
