import { Badge, Button, buttonVariants, Field, Input } from "@mos/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { WelcomeFrame } from "@/components/brand-mark";
import { readSession } from "@/lib/auth";
import { config } from "@/lib/config";
import { orgOfPath } from "@/lib/accounts";
import { safeReturnTo } from "@/lib/session";

import { devAdminSignIn, devSignIn } from "./actions";
import { DevSignInForm } from "./dev-form";

export const metadata: Metadata = { title: "Sign in" };

// Decided per request: the page exists only when the dev secret is configured at runtime.
export const dynamic = "force-dynamic";

export default async function DevSignIn({
  searchParams,
}: {
  searchParams: Promise<{
    returnTo?: string;
    error?: string;
    step_up?: string;
    admin?: string;
    add?: string;
    hint?: string;
    email?: string;
  }>;
}) {
  if (!config().devAuthSecret) notFound();
  const { returnTo, error, step_up, admin: adminParam, add, hint, email: typed } = await searchParams;
  const admin = adminParam === "1";
  const stepUp = admin || step_up === "1";
  const returnPath = safeReturnTo(returnTo);
  // After an error the address that was typed comes back, so it can be corrected.
  const email =
    typed?.slice(0, 254) ??
    (admin ? undefined : stepUp ? (await readSession(orgOfPath(returnPath)))?.email : hint);
  return (
    <WelcomeFrame>
      <div className="mos-liquid welcome-card w-full max-w-sm p-7 sm:p-8">
        <div className="mb-4 flex items-center justify-between">
          <h1 className="text-lg font-semibold">
            {admin
              ? "Platform admin sign-in"
              : stepUp
                ? "Confirm it's you"
                : add === "1"
                  ? "Add another account"
                  : "Developer sign-in"}
          </h1>
          <Badge tone="warning">Local only</Badge>
        </div>
        <p className="mb-4 text-sm text-fg-muted">
          {admin
            ? "For the platform operator: a separate sign-in, always with a second factor. Locally, any six digits stand in for the code."
            : stepUp
              ? "This change needs a recent sign-in with a second factor. Locally, any six digits stand in for the code from an authenticator app."
              : "Signs a short-lived token with the local development secret. Staging and production use the configured identity provider."}
        </p>
        <DevSignInForm action={admin ? devAdminSignIn : devSignIn}>
          {admin ? null : <input type="hidden" name="returnTo" value={returnPath} />}
          {stepUp && !admin ? <input type="hidden" name="step_up" value="1" /> : null}
          {add === "1" && !admin ? <input type="hidden" name="add" value="1" /> : null}
          <Field id="email" label="Email" error={error === "email" ? "Enter a valid email address" : undefined}>
            <Input id="email" name="email" type="email" required autoComplete="email" defaultValue={email} />
          </Field>
          {stepUp ? (
            <Field id="code" label="Authentication code" error={error === "code" ? "Enter six digits" : undefined}>
              <Input id="code" name="code" inputMode="numeric" autoComplete="one-time-code" required />
            </Field>
          ) : null}
          <Button type="submit" size="lg" className="w-full">{stepUp && !admin ? "Confirm" : "Sign in"}</Button>
        </DevSignInForm>
        {stepUp && !admin ? (
          <Link href={returnPath} className={buttonVariants({ variant: "ghost", size: "sm", className: "mt-3 w-full" })}>
            Cancel and go back
          </Link>
        ) : null}
      </div>
    </WelcomeFrame>
  );
}
