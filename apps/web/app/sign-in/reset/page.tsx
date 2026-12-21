import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { BrandLogo, WelcomeFrame } from "@/components/brand-mark";
import { config } from "@/lib/config";

import { ResetForm } from "./reset-form";

export const metadata: Metadata = {
  title: "Choose a new password",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

/** Where the "choose a new password" email links to (own sign-in screens only). */
export default async function ResetPassword({ searchParams }: { searchParams: Promise<{ token?: string }> }) {
  if (!config().ownSignIn) notFound();
  const token = (await searchParams).token ?? "";
  return (
    <WelcomeFrame>
      <div className="mos-liquid welcome-card w-full max-w-[25rem]">
        <div className="mos-signin">
          <div className="mos-signin-head">
            <h1 className="mos-signin-title">
              <span className="sr-only">Welcome to </span>
              <BrandLogo id="reset-logo" className="mos-logo mos-signin-logo" />
            </h1>
            <p className="text-sm text-fg-muted">Choose a new password.</p>
          </div>
          <ResetForm token={token} />
        </div>
      </div>
    </WelcomeFrame>
  );
}
