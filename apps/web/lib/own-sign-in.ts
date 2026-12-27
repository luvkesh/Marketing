import "server-only";

import { cookies, headers } from "next/headers";

import type { OwnSignInState } from "@/app/sign-in/own-actions";

import { writeAddedSession, writeSession } from "./auth";
import { config } from "./config";
import { methods, secondStepOn } from "./second-step";
import { contactEmail } from "./site-pricing";
import { PENDING_SIGN_IN_COOKIE, type Session, seal, unseal } from "./session";
import type { Pending, Visitor } from "./workos";

/**
 * A sign-in on the own screens that is half done: the address is checked but a code, an
 * email check or the authenticator app is still to come. Kept sealed in a cookie for ten
 * minutes, so nothing about it reaches the browser in the clear.
 */
/** Signed in at WorkOS, with the app's own second step still to do (MOS_SECOND_STEP=own). */
export interface SecondStepPending {
  kind: "second_step";
  email: string;
  session: Session;
  /** The code is for a first phone number being set up (not one already there). */
  firstPhone?: boolean;
}

export interface PendingSignIn {
  pending: Pending | SecondStepPending;
  returnTo: string;
  /** The challenge the code answers, once one is made. */
  challengeId?: string;
  /** From "Add another account": stored beside the accounts already here (writeAddedSession). */
  add?: boolean;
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

/**
 * Signed in at WorkOS. With the app's own second step the session waits in the pending
 * cookie until its code is right; otherwise it is the person's session now.
 */
export async function signedIn(session: Session, email: string, returnTo: string, add = false): Promise<OwnSignInState> {
  const who = session.email || email;
  if (secondStepOn()) {
    const found = await methods(session.accessToken);
    await writePending({
      pending: { kind: "second_step", email: who, session: { ...session, email: who } },
      returnTo,
      ...(add ? { add: true } : {}),
    });
    return {
      step: "second_choose",
      email: who,
      methods: found.methods,
      channels: found.channels,
      // No channel to send a code by: the screen gives an address to write to, not a dead end.
      ...(found.channels.length === 0 ? { contact: contactEmail() } : {}),
    };
  }
  const go = await keep({ ...session, email: who }, returnTo, add);
  await clearPending();
  return { step: "email", go };
}

/**
 * Stores a finished sign-in and says where to go: back to `returnTo`, or, for "Add another
 * account", into the added account's business (or the list when it has none yet).
 */
export async function keep(session: Session, returnTo: string, add: boolean): Promise<string> {
  if (add) return writeAddedSession(session);
  await writeSession(session);
  return returnTo;
}

