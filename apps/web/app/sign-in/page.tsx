import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { WelcomeFrame } from "@/components/brand-mark";
import { SignInPanel } from "@/components/sign-in";
import { readSession } from "@/lib/auth";
import { config } from "@/lib/config";
import { safeReturnTo } from "@/lib/session";

export const metadata: Metadata = {
  title: "Sign in",
  robots: { index: false, follow: false },
};

/** The sign-in pop-up as a page: for links, and for browsers without scripts. */
export default async function SignIn({ searchParams }: { searchParams: Promise<{ returnTo?: string }> }) {
  const returnTo = safeReturnTo((await searchParams).returnTo);
  if (await readSession()) redirect(returnTo);
  return (
    <WelcomeFrame>
      <div className="mos-liquid welcome-card w-full max-w-[25rem]">
        <SignInPanel id="signin-page" returnTo={returnTo} providers={config().signInProviders} />
      </div>
    </WelcomeFrame>
  );
}
