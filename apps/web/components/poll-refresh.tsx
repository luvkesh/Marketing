"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState, useTransition } from "react";

import { notePolling, pollDelay } from "@/lib/poll";

/**
 * Re-renders the page's server components every few seconds while something is in progress.
 * One round at a time: the next starts only after the last has finished, later when the
 * server was slow, and not at all while the tab is hidden. When a round fails, the page's
 * error screen keeps trying with back-off (`lib/poll.ts`).
 */
export function PollRefresh({ seconds }: { seconds: number }) {
  const router = useRouter();
  const path = usePathname();
  const [pending, startTransition] = useTransition();
  const [round, setRound] = useState(0);
  const startedAt = useRef<number | null>(null);
  // Each render of this component is a round that came back: the failures start again.
  useEffect(() => {
    notePolling(path, seconds);
  }, [path, seconds, round, pending]);
  useEffect(() => {
    if (pending) return;
    const took = startedAt.current === null ? 0 : Date.now() - startedAt.current;
    const delay = pollDelay(seconds, took);
    let timer = 0;
    const tick = () => {
      if (document.hidden) {
        timer = window.setTimeout(tick, delay);
        return;
      }
      startedAt.current = Date.now();
      setRound((r) => r + 1);
      startTransition(() => router.refresh());
    };
    timer = window.setTimeout(tick, delay);
    return () => window.clearTimeout(timer);
  }, [pending, round, router, seconds]);
  return null;
}
