"use client";

import { Button, InlineAlert } from "@mos/ui";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { DocumentTitle } from "@/components/document-title";
import { notFoundLinks } from "@/lib/not-found";

/**
 * A page of this brand that failed. Shown inside the brand's frame, so the menu, search and
 * pause status stay, with Retry and a way back to Home.
 */
export default function BrandError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  const home = notFoundLinks(usePathname(), [])?.home ?? "/o";
  return (
    <div className="mx-auto w-full max-w-xl">
      <DocumentTitle title="Something went wrong" />
      <h1 className="mb-4 text-2xl font-semibold tracking-tight">Something went wrong</h1>
      <InlineAlert tone="danger" title="This page could not be shown just now">
        <p>Try again in a moment. If it keeps happening, tell support what you were doing.</p>
        {error.digest ? <p className="mt-1 text-[12px]">Reference for support: {error.digest}</p> : null}
        <div className="mt-3 flex flex-wrap gap-2">
          <Button variant="secondary" size="sm" onClick={reset}>
            Try again
          </Button>
          <Button asChild variant="ghost" size="sm">
            <Link href={home}>Go to Home</Link>
          </Button>
        </div>
      </InlineAlert>
    </div>
  );
}
