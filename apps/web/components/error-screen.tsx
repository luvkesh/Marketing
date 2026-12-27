"use client";

import { Button, InlineAlert } from "@mos/ui";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import { DocumentTitle } from "@/components/document-title";
import { notePollFailure, pollRetryAfter } from "@/lib/poll";
import { canReloadNow, errorWords, isStaleBuildError, reloadOnce } from "@/lib/recovery";

export interface ErrorScreenProps {
  error: Error & { digest?: string };
  /** Next.js's retry: refreshes the server part of the page and renders it again. */
  retry: () => void;
  /** Where "Go to Home" leads, when there is a home for this place. */
  home?: string;
}

/**
 * What a person sees when part of the app fails: plain words, a Try again that really asks
 * the server again, and a way back. A page from an earlier version of the app reloads.
 */
export function ErrorScreen({ error, retry, home }: ErrorScreenProps) {
  const stale = isStaleBuildError(error);
  // A code file of this page is gone after an update: only a full load can fetch the new one
  // (once in a short while, so a broken build cannot reload forever).
  const autoReload = useMemo(() => stale && typeof window !== "undefined" && canReloadNow(), [stale]);
  const [pressed, setPressed] = useState(false);
  const reloading = autoReload || pressed;
  useEffect(() => {
    if (autoReload) reloadOnce();
  }, [autoReload]);
  // The page was waiting for something and one refresh failed: keep trying by itself, slower
  // each time, so the wait does not end for good on one failed round.
  const path = usePathname();
  // `error` is a dependency on purpose: each new failure waits longer.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const autoDelay = useMemo(() => (stale ? null : pollRetryAfter(path)), [error, path, stale]);
  const autoIn = autoDelay === null ? null : Math.round(autoDelay / 1000);
  useEffect(() => {
    if (autoDelay === null) return;
    notePollFailure(path);
    const timer = window.setTimeout(retry, autoDelay);
    return () => window.clearTimeout(timer);
  }, [autoDelay, path, retry]);
  const words = errorWords(error);
  const again = () => {
    if (stale) {
      setPressed(true);
      window.location.reload();
      return;
    }
    retry();
  };
  return (
    <div className="w-full max-w-md" role="alert">
      <DocumentTitle title={stale ? "The app was just updated" : "Something went wrong"} />
      <InlineAlert tone="danger" title={stale ? "The app was just updated" : "Something went wrong"}>
        <p>
          {!stale
            ? words.lead
            : reloading
              ? "Reloading the page into the new version…"
              : "This page is from an earlier version of the app. Reload it to carry on."}
        </p>
        {autoIn !== null && !stale ? (
          <p className="mt-2">The page could not refresh just now. It tries again by itself in {autoIn} seconds.</p>
        ) : null}
        {words.reference && !stale ? <p className="mt-2 text-[0.75rem] text-fg-muted">{words.reference}</p> : null}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button variant="secondary" size="sm" onClick={again} disabled={reloading}>
            {stale ? "Reload" : "Try again"}
          </Button>
          {home ? (
            <Button asChild variant="ghost" size="sm">
              <Link href={home}>Go to Home</Link>
            </Button>
          ) : null}
          <Button asChild variant="ghost" size="sm">
            <Link href="/o">Your businesses</Link>
          </Button>
        </div>
      </InlineAlert>
    </div>
  );
}
