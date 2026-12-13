import { Button, Card, InlineAlert } from "@mos/ui";
import { redirect } from "next/navigation";

import { readSession } from "@/lib/auth";

export default async function Landing({
  searchParams,
}: {
  searchParams: Promise<{ error?: string }>;
}) {
  if (await readSession()) redirect("/o");
  const { error } = await searchParams;
  return (
    <main className="mx-auto mt-24 max-w-md px-4">
      <Card className="flex flex-col gap-4">
        <h1 className="text-2xl font-semibold tracking-tight">AI Marketing &amp; Growth OS</h1>
        <p className="text-sm text-fg-muted">
          Set objectives, budgets and guardrails. AI agents plan, create and measure inside them.
        </p>
        {error ? (
          <InlineAlert tone="danger" title="Sign-in did not complete">
            Please try again.
          </InlineAlert>
        ) : null}
        <Button asChild>
          <a href="/auth/login">Sign in</a>
        </Button>
      </Card>
    </main>
  );
}
