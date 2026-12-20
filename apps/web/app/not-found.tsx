import { Button, EmptyState } from "@mos/ui";
import type { Metadata } from "next";
import Link from "next/link";

import { WelcomeFrame } from "@/components/brand-mark";
import { readSession } from "@/lib/auth";

export const metadata: Metadata = { title: "Page not found" };

export default async function NotFound() {
  // A visitor who is not signed in goes back to the public home page, not to a sign-in.
  const signedIn = Boolean(await readSession().catch(() => null));
  return (
    <WelcomeFrame>
      <div data-slot="card" className="mos-liquid welcome-card w-full max-w-md p-4">
        <EmptyState title="Page not found">
          <p>This page does not exist, or you do not have access to it.</p>
          <Button asChild variant="secondary" className="mt-4">
            {signedIn ? <Link href="/o">Back to your organizations</Link> : <Link href="/">Back to the home page</Link>}
          </Button>
        </EmptyState>
      </div>
    </WelcomeFrame>
  );
}
