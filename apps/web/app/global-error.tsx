"use client";

import "./globals.css";

import { WelcomeFrame } from "@/components/brand-mark";
import { ErrorScreen } from "@/components/error-screen";

/**
 * An error in the root layout itself (preferences, the viewport) replaces the whole page, so
 * this boundary brings its own <html> and <body> and the library's styles, and shows the same
 * screen as app/error.tsx instead of Next's unstyled default (t1-15).
 */
export default function GlobalError({ error, retry }: { error: Error & { digest?: string }; retry: () => void }) {
  return (
    <html lang="en-IN">
      <body className="min-h-screen font-sans antialiased">
        <WelcomeFrame>
          <ErrorScreen error={error} retry={retry} />
        </WelcomeFrame>
      </body>
    </html>
  );
}
