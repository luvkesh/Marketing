import { Badge, Button, Card, Field, Input } from "@mos/ui";
import { notFound } from "next/navigation";

import { readSession } from "@/lib/auth";
import { config } from "@/lib/config";
import { safeReturnTo } from "@/lib/session";

import { devSignIn } from "./actions";

// Decided per request: the page exists only when the dev secret is configured at runtime.
export const dynamic = "force-dynamic";

export default async function DevSignIn({
  searchParams,
}: {
  searchParams: Promise<{ returnTo?: string; error?: string; step_up?: string }>;
}) {
  if (!config().devAuthSecret) notFound();
  const { returnTo, error, step_up } = await searchParams;
  const stepUp = step_up === "1";
  const email = stepUp ? (await readSession())?.email : undefined;
  return (
    <main className="mx-auto mt-24 max-w-sm px-4">
      <Card>
        <div className="mb-4 flex items-center justify-between">
          <h1 className="text-lg font-semibold">{stepUp ? "Confirm it's you" : "Developer sign-in"}</h1>
          <Badge tone="warning">Local only</Badge>
        </div>
        <p className="mb-4 text-sm text-fg-muted">
          {stepUp
            ? "This change needs a recent sign-in with a second factor. Locally, any six digits stand in for the code from an authenticator app."
            : "Signs a short-lived token with the local development secret. Staging and production use the configured identity provider."}
        </p>
        <form action={devSignIn} className="flex flex-col gap-4">
          <input type="hidden" name="returnTo" value={safeReturnTo(returnTo)} />
          {stepUp ? <input type="hidden" name="step_up" value="1" /> : null}
          <Field id="email" label="Email" error={error === "email" ? "Enter a valid email address" : undefined}>
            <Input id="email" name="email" type="email" required autoComplete="email" defaultValue={email} />
          </Field>
          {stepUp ? (
            <Field id="code" label="Authentication code" error={error === "code" ? "Enter six digits" : undefined}>
              <Input id="code" name="code" inputMode="numeric" autoComplete="one-time-code" required />
            </Field>
          ) : null}
          <Button type="submit">{stepUp ? "Confirm" : "Sign in"}</Button>
        </form>
      </Card>
    </main>
  );
}
