import { afterEach, describe, expect, it, vi } from "vitest";

import { debounce, eventsUrl, statusAfterError } from "@/lib/live";

afterEach(() => {
  vi.useRealTimers();
});

describe("live updates", () => {
  it("builds the events URL for a brand or one run", () => {
    expect(eventsUrl("o-1", "b-1")).toBe("/o/o-1/b/b-1/workflows/events");
    expect(eventsUrl("o-1", "b-1", "r 1")).toBe("/o/o-1/b/b-1/workflows/events?run=r%201");
  });

  it("only gives up when the browser closed the stream for good", () => {
    expect(statusAfterError(0)).toBe("connecting");
    expect(statusAfterError(2)).toBe("stopped");
  });

  it("refreshes once after a burst of events", () => {
    vi.useFakeTimers();
    const fn = vi.fn();
    const refresh = debounce(fn, 300);
    refresh.call();
    vi.advanceTimersByTime(200);
    refresh.call();
    refresh.call();
    vi.advanceTimersByTime(299);
    expect(fn).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(fn).toHaveBeenCalledTimes(1);
    refresh.call();
    refresh.cancel();
    vi.advanceTimersByTime(1000);
    expect(fn).toHaveBeenCalledTimes(1);
  });
});
