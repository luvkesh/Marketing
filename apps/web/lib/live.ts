/** Live updates over server-sent events (the workflows pages, backlog 2.2.6). */

export type LiveStatus = "connecting" | "live" | "stopped";

export const LIVE_LABEL: Record<LiveStatus, string> = {
  connecting: "Connecting to live updates…",
  live: "Live: this page updates as work moves.",
  stopped: "Live updates stopped. Reload the page to see the latest.",
};

/** EventSource retries by itself unless it closed for good (CLOSED is 2). */
export const statusAfterError = (readyState: number): LiveStatus => (readyState === 2 ? "stopped" : "connecting");

export function eventsUrl(org: string, brand: string, run?: string): string {
  const base = `/o/${org}/b/${brand}/workflows/events`;
  return run ? `${base}?run=${encodeURIComponent(run)}` : base;
}

/** Refreshes once a burst of events has settled, instead of once per event. */
export function debounce(fn: () => void, ms: number): { call: () => void; cancel: () => void } {
  let timer: ReturnType<typeof setTimeout> | undefined;
  return {
    call: () => {
      clearTimeout(timer);
      timer = setTimeout(fn, ms);
    },
    cancel: () => clearTimeout(timer),
  };
}
