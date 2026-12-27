"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { debounce, LIVE_LABEL, type LiveStatus, statusAfterError } from "@/lib/live";

/**
 * Listens for server-sent events and re-renders the page's server components when something
 * changes. What the person typed in forms stays, because client components keep their state
 * across a refresh.
 */
export function LiveRefresh({ url }: { url: string }) {
  const router = useRouter();
  const [status, setStatus] = useState<LiveStatus>("connecting");
  useEffect(() => {
    const source = new EventSource(url);
    const refresh = debounce(() => router.refresh(), 300);
    source.onopen = () => setStatus("live");
    source.addEventListener("change", refresh.call);
    source.onerror = () => setStatus(statusAfterError(source.readyState));
    return () => {
      refresh.cancel();
      source.close();
    };
  }, [url, router]);
  return (
    <p role="status" className="mb-4 text-[0.8125rem] text-fg-muted">
      {LIVE_LABEL[status]}
    </p>
  );
}
