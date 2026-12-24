"use client";

import { WelcomeFrame } from "@/components/brand-mark";
import { ErrorScreen } from "@/components/error-screen";

export default function ErrorBoundary({ error, retry }: { error: Error & { digest?: string }; retry: () => void }) {
  return (
    <WelcomeFrame>
      <ErrorScreen error={error} retry={retry} />
    </WelcomeFrame>
  );
}
