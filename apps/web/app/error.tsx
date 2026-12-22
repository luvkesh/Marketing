"use client";

import { Button, InlineAlert } from "@mos/ui";
import Link from "next/link";

import { WelcomeFrame } from "@/components/brand-mark";
import { DocumentTitle } from "@/components/document-title";

export default function ErrorBoundary({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <WelcomeFrame>
      <div className="w-full max-w-md">
        <DocumentTitle title="Something went wrong" />
        <h1 className="mb-4 text-center text-2xl font-semibold tracking-tight">Something went wrong</h1>
        <InlineAlert tone="danger" title="This page could not be shown just now">
          <p>Try again in a moment. If it keeps happening, tell support what you were doing.</p>
          {error.digest ? <p className="mt-1 text-[12px]">Reference for support: {error.digest}</p> : null}
          <div className="mt-3 flex flex-wrap gap-2">
            <Button variant="secondary" size="sm" onClick={reset}>
              Try again
            </Button>
            <Button asChild variant="ghost" size="sm">
              <Link href="/o">Go to your businesses</Link>
            </Button>
          </div>
        </InlineAlert>
      </div>
    </WelcomeFrame>
  );
}
