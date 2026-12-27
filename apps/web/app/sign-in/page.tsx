import { buttonVariants } from "@mos/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";

import { WelcomeFrame } from "@/components/brand-mark";
import { SignInPanel } from "@/components/sign-in";
import { orgOfPath } from "@/lib/accounts";
import { approvalSignInIntro } from "@/lib/approval-links";
import { readSession } from "@/lib/auth";
import { config } from "@/lib/config";
import { readPending } from "@/lib/own-sign-in";
import { methods } from "@/lib/second-step";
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
  searchParams: Promise<{ returnTo?: string; again?: string; add?: string; hint?: string }>;
}) {
  const params = await searchParams;
  const again = params.again === "1";
  // "Add another account", or "Sign in again" for one that is signed out: someone else may be
  // signed in already, and that is no reason to send them away.
  const add = params.add === "1";
  const rawHint = (params.hint ?? "").trim().toLowerCase();
  const hint = rawHint.length <= 254 && /^[^\s@]+@[^\s@]+$/.test(rawHint) ? rawHint : undefined;
  const cfg = config();
  let returnTo = safeReturnTo(params.returnTo);
  if (!again && !add && !hint && (await readSession())) redirect(returnTo);
  let ownInitial: OwnSignInState | undefined = hint ? { step: "email", email: hint } : undefined;
  if (cfg.ownSignIn) {
    const pending = await readPending();
    if (pending?.pending.kind === "second_step") {
      // Back from Google, Apple, Microsoft or a company: the app's own second step is next.
      returnTo = pending.returnTo;
      const found = await methods(pending.pending.session.accessToken).catch(() => null);
      if (found) ownInitial = { step: "second_choose", email: pending.pending.email, ...found };
    } else if (pending) {
      returnTo = pending.returnTo;
      const step = pending.pending.kind === "verify_email" ? "verify" : pending.pending.kind === "enrol" ? "enrol" : "app_code";
      ownInitial = { step, email: pending.pending.email };
    } else if (again) {
      // Confirming it's you: the signed-in address is filled in.
      const email = (await readSession(orgOfPath(returnTo)))?.email;
      if (email) ownInitial = { step: "email", email };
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
          add={add}
          intro={
            again
              ? "Please sign in again to confirm it's you."
              : add
                ? "Sign in with another email. It is added beside the accounts already here."
                : hint
                  ? `Sign in again as ${hint}.`
                  : (approvalSignInIntro(returnTo) ?? undefined)
          }
        />
        {again ? (
          <Link href={returnTo} className={buttonVariants({ variant: "ghost", size: "sm" })}>
            Cancel and go back
          </Link>
        ) : null}
      </div>
    </WelcomeFrame>
  );
}
