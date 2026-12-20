import "server-only";

import { cookies, headers } from "next/headers";

import { config } from "./config";
import { PENDING_SIGN_IN_COOKIE, seal, unseal } from "./session";
import type { Pending, Visitor } from "./workos";

/**
 * A sign-in on the own screens that is half done: the address is checked but a code, an
 * email check or the authenticator app is still to come. Kept sealed in a cookie for ten
 * minutes, so nothing about it reaches the browser in the clear.
 */
export interface PendingSignIn {
  pending: Pending;
  returnTo: string;
  /** The challenge the authenticator code answers, once one is made. */
  challengeId?: string;
}

const TEN_MINUTES = 600;

export async function readPending(): Promise<PendingSignIn | null> {
  const jar = await cookies();
  return unseal<PendingSignIn>(jar.get(PENDING_SIGN_IN_COOKIE)?.value, config().sessionSecret, PENDING_SIGN_IN_COOKIE);
}

export async function writePending(value: PendingSignIn): Promise<void> {
  const expires = Math.floor(Date.now() / 1000) + TEN_MINUTES;
  (await cookies()).set(PENDING_SIGN_IN_COOKIE, await seal(value, config().sessionSecret, PENDING_SIGN_IN_COOKIE, expires), {
    httpOnly: true,
    secure: config().webUrl.startsWith("https://"),
    sameSite: "lax",
    path: "/",
    maxAge: TEN_MINUTES,
  });
}

export async function clearPending(): Promise<void> {
  (await cookies()).delete(PENDING_SIGN_IN_COOKIE);
}

/** The browser's address and user agent, for WorkOS's bot protection. */
export async function visitor(): Promise<Visitor> {
  const h = await headers();
  // The load balancer adds the address it saw at the end; earlier entries are the client's own.
  const forwarded = h.get("x-forwarded-for")?.split(",").pop()?.trim();
  const ip = forwarded || h.get("x-real-ip") || undefined;
  return {
    ...(ip && /^[0-9a-fA-F.:]{3,45}$/.test(ip) ? { ipAddress: ip } : {}),
    ...(h.get("user-agent") ? { userAgent: h.get("user-agent")!.slice(0, 500) } : {}),
  };
}
