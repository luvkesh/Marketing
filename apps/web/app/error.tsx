"use client";

import { Button, InlineAlert } from "@mos/ui";

export default function ErrorBoundary({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <main className="mx-auto mt-24 max-w-md px-4">
      <InlineAlert tone="danger" title="Something went wrong">
        <p>{error.digest ? `Reference: ${error.digest}` : "Please try again."}</p>
        <Button variant="secondary" size="sm" className="mt-3" onClick={reset}>
          Retry
        </Button>
      </InlineAlert>
    </main>
  );
}
