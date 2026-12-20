import { beforeAll, describe, expect, it, vi } from "vitest";

import { announceOpen, closeWhenOtherOpens } from "@/lib/overlays";

describe("one overlay at a time", () => {
  // The node test environment has no window: an event target stands in for it.
  beforeAll(() => {
    vi.stubGlobal("window", new EventTarget());
  });

  it("closes the Ask panel when the palette opens, and the other way round", () => {
    const closeAsk = vi.fn();
    const closePalette = vi.fn();
    const stopAsk = closeWhenOtherOpens("ask", closeAsk);
    const stopPalette = closeWhenOtherOpens("palette", closePalette);

    announceOpen("palette");
    expect(closeAsk).toHaveBeenCalledTimes(1);
    expect(closePalette).not.toHaveBeenCalled();

    announceOpen("ask");
    expect(closePalette).toHaveBeenCalledTimes(1);
    expect(closeAsk).toHaveBeenCalledTimes(1);

    stopAsk();
    stopPalette();
    announceOpen("palette");
    expect(closeAsk).toHaveBeenCalledTimes(1);
  });
});
