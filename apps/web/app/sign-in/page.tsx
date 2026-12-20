import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { WelcomeFrame } from "@/components/brand-mark";
import { SignInPanel } from "@/components/sign-in";
import { readSession } from "@/lib/auth";
import { config } from "@/lib/config";
import { readPending } from "@/lib/own-sign-in";
import { safeReturnTo } from "@/lib/session";

import type { OwnSignInState } from "./own-actions";

export const metadata: Metadata = {
  title: "Sign in",
  robots: { index: false, follow: false },
};

/**
 * The sign-in pop-up as a page: for links, for browsers without scripts, for a fresh sign-in
 * before a sensitive change (`again=1`), and, on the own screens, for a sign-in with Google,
 * Apple, Microsoft or a company that still needs its two-step code or email check.
 */
export default async function SignIn({
  searchParams,
}: {
  searchParams: Promise<{ returnTo?: string; again?: string }>;
}) {
  const params = await searchParams;
  const again = params.again === "1";
  const cfg = config();
  let returnTo = safeReturnTo(params.returnTo);
  if (!again && (await readSession())) redirect(returnTo);
  let ownInitial: OwnSignInState | undefined;
  if (cfg.ownSignIn) {
    const pending = await readPending();
    if (pending) {
      returnTo = pending.returnTo;
      const step = pending.pending.kind === "verify_email" ? "verify" : pending.pending.kind === "enrol" ? "enrol" : "app_code";
      ownInitial = { step, email: pending.pending.email };
    }
  }
  return (
    <WelcomeFrame>
      <div className="mos-liquid welcome-card w-full max-w-[25rem]">
        <SignInPanel
          id="signin-page"
          returnTo={returnTo}
          providers={cfg.signInProviders}
          own={cfg.ownSignIn !== null}
          ownInitial={ownInitial}
          intro={again ? "Please sign in again to confirm it's you." : undefined}
        />
      </div>
    </WelcomeFrame>
  );
}
