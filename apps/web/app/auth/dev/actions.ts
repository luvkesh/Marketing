"use server";

import { SignJWT } from "jose";
import { redirect } from "next/navigation";

import { adminExpiry, writeAdminSession } from "@/lib/admin";
import { AccountsFull, writeAddedSession, writeSession } from "@/lib/auth";
import { config } from "@/lib/config";
import { ADMIN_PATH, safeReturnTo } from "@/lib/session";
import { DEV_CODE } from "@/lib/step-up";

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/**
 * Local/CI only: signs an HS256 token that the API accepts when it runs with the same
 * MOS_AUTH_DEV_SECRET. Both apps refuse that secret in staging and production.
 *
 * Like a provider's access token (RFC 9068), it says when and how the person signed in:
 * `auth_time`, and `amr` with `mfa` only when they confirmed with a code (MFA step-up).
 */
export async function devSignIn(formData: FormData): Promise<void> {
  const cfg = config();
  if (!cfg.devAuthSecret) throw new Error("dev sign-in is disabled");
  const email = String(formData.get("email") ?? "").trim().toLowerCase();
  const returnTo = safeReturnTo(String(formData.get("returnTo") ?? ""));
  const stepUp = formData.get("step_up") === "1";
  // The typed address goes back with the error (local sign-in only), so it can be corrected.
  const typed = email.slice(0, 254);
  const retry = (error: string) =>
    redirect(
      `/auth/dev?${new URLSearchParams({ returnTo, error, ...(typed ? { email: typed } : {}), ...(stepUp ? { step_up: "1" } : {}) }).toString()}`,
    );
  if (!EMAIL.test(email)) retry("email");
  if (stepUp && !DEV_CODE.test(String(formData.get("code") ?? "").trim())) retry("code");
  const now = Math.floor(Date.now() / 1000);
  const expiresAt = now + 8 * 3600;
  const token = await new SignJWT({ email, auth_time: now, amr: stepUp ? ["pwd", "otp", "mfa"] : ["pwd"] })
    .setProtectedHeader({ alg: "HS256" })
    .setSubject(`dev:${email}`)
    .setIssuer(process.env.MOS_AUTH_DEV_ISSUER ?? "mos-dev")
    .setAudience(process.env.MOS_AUTH_AUDIENCE ?? "mos-api")
    .setIssuedAt(now)
    .setExpirationTime(expiresAt)
    .sign(new TextEncoder().encode(cfg.devAuthSecret));
  const add = formData.get("add") === "1";
  let next = returnTo;
  try {
    const session = { accessToken: token, expiresAt, email, subject: `dev:${email}` };
    if (add) next = await writeAddedSession(session, returnTo);
    else await writeSession(session);
  } catch (error) {
    if (error instanceof AccountsFull) redirect("/o?notice=accounts_full");
    throw error;
  }
  redirect(next);
}

/**
 * Local/CI only: an operator's token for the platform admin API's audience, always with a
 * second factor. The API still checks the subject (`dev:<email>`) against its allow list.
 */
export async function devAdminSignIn(formData: FormData): Promise<void> {
  const cfg = config();
  if (!cfg.devAuthSecret) throw new Error("dev sign-in is disabled");
  const email = String(formData.get("email") ?? "").trim().toLowerCase();
  const typed = email.slice(0, 254);
  const retry = (error: string) =>
    redirect(`/auth/dev?${new URLSearchParams({ admin: "1", error, ...(typed ? { email: typed } : {}) }).toString()}`);
  if (!EMAIL.test(email)) retry("email");
  if (!DEV_CODE.test(String(formData.get("code") ?? "").trim())) retry("code");
  const now = Math.floor(Date.now() / 1000);
  const tokenExpiresAt = now + 8 * 3600;
  const token = await new SignJWT({ email, auth_time: now, amr: ["pwd", "otp", "mfa"] })
    .setProtectedHeader({ alg: "HS256" })
    .setSubject(`dev:${email}`)
    .setIssuer(process.env.MOS_AUTH_DEV_ISSUER ?? "mos-dev")
    .setAudience(process.env.MOS_ADMIN_AUDIENCE ?? "mos-admin")
    .setIssuedAt(now)
    .setExpirationTime(tokenExpiresAt)
    .sign(new TextEncoder().encode(cfg.devAuthSecret));
  await writeAdminSession({
    accessToken: token,
    expiresAt: adminExpiry(tokenExpiresAt, now, cfg.adminSessionSeconds),
    email,
  });
  redirect(ADMIN_PATH);
}
