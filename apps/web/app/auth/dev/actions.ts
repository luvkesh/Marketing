"use server";

import { SignJWT } from "jose";
import { redirect } from "next/navigation";

import { writeSession } from "@/lib/auth";
import { config } from "@/lib/config";
import { safeReturnTo } from "@/lib/session";

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/**
 * Local/CI only: signs an HS256 token that the API accepts when it runs with the same
 * MOS_AUTH_DEV_SECRET. Both apps refuse that secret in staging and production.
 */
export async function devSignIn(formData: FormData): Promise<void> {
  const cfg = config();
  if (!cfg.devAuthSecret) throw new Error("dev sign-in is disabled");
  const email = String(formData.get("email") ?? "").trim().toLowerCase();
  if (!EMAIL.test(email)) redirect("/auth/dev?error=email");
  const expiresAt = Math.floor(Date.now() / 1000) + 8 * 3600;
  const token = await new SignJWT({ email })
    .setProtectedHeader({ alg: "HS256" })
    .setSubject(`dev:${email}`)
    .setIssuer(process.env.MOS_AUTH_DEV_ISSUER ?? "mos-dev")
    .setAudience(process.env.MOS_AUTH_AUDIENCE ?? "mos-api")
    .setIssuedAt()
    .setExpirationTime(expiresAt)
    .sign(new TextEncoder().encode(cfg.devAuthSecret));
  await writeSession({ accessToken: token, expiresAt, email });
  redirect(safeReturnTo(String(formData.get("returnTo") ?? "")));
}
