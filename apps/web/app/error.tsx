"use client";

import { Button, InlineAlert } from "@mos/ui";

import { WelcomeFrame } from "@/components/brand-mark";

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
        <InlineAlert tone="danger" title="Something went wrong">
          <p>{error.digest ? `Reference: ${error.digest}` : "Please try again."}</p>
          <Button variant="secondary" size="sm" className="mt-3" onClick={reset}>
            Retry
          </Button>
        </InlineAlert>
      </div>
    </WelcomeFrame>
  );
}
