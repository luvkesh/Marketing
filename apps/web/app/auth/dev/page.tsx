import { Badge, Button, Card, Field, Input } from "@mos/ui";
import { notFound } from "next/navigation";

import { config } from "@/lib/config";
import { safeReturnTo } from "@/lib/session";

import { devSignIn } from "./actions";

// Decided per request: the page exists only when the dev secret is configured at runtime.
export const dynamic = "force-dynamic";

export default async function DevSignIn({
  searchParams,
}: {
  searchParams: Promise<{ returnTo?: string; error?: string }>;
}) {
  if (!config().devAuthSecret) notFound();
  const { returnTo, error } = await searchParams;
  return (
    <main className="mx-auto mt-24 max-w-sm px-4">
      <Card>
        <div className="mb-4 flex items-center justify-between">
          <h1 className="text-lg font-semibold">Developer sign-in</h1>
          <Badge tone="warning">Local only</Badge>
        </div>
        <p className="mb-4 text-sm text-fg-muted">
          Signs a short-lived token with the local development secret. Staging and production
          use the configured identity provider.
        </p>
        <form action={devSignIn} className="flex flex-col gap-4">
          <input type="hidden" name="returnTo" value={safeReturnTo(returnTo)} />
          <Field id="email" label="Email" error={error ? "Enter a valid email address" : undefined}>
            <Input id="email" name="email" type="email" required autoComplete="email" />
          </Field>
          <Button type="submit">Sign in</Button>
        </form>
      </Card>
    </main>
  );
}
