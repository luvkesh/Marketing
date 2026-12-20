import { afterEach, describe, expect, it, vi } from "vitest";

import { announceSound, onOtherSound } from "@/lib/landing-sound";

describe("landing page sound", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("quiets the other speaker, never the one that spoke, and stops listening when undone", () => {
    vi.stubGlobal("window", new EventTarget());
    const video = vi.fn();
    const tour = vi.fn();
    const undoVideo = onOtherSound("video", video);
    onOtherSound("tour", tour);

    announceSound("tour");
    expect(video).toHaveBeenCalledTimes(1);
    expect(tour).not.toHaveBeenCalled();

    announceSound("video");
    expect(video).toHaveBeenCalledTimes(1);
    expect(tour).toHaveBeenCalledTimes(1);

    undoVideo();
    announceSound("tour");
    expect(video).toHaveBeenCalledTimes(1);
  });
});
