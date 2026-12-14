import { describe, expect, it } from "vitest";

import { attentionItems } from "@/lib/attention";

describe("attentionItems", () => {
  it("lists what waits on a person, with the API's reasons and where to act", () => {
    const items = attentionItems(
      [
        { status: "held", reason: "The Simulated Instagram sign-in expired: reconnect it, then reschedule." },
        { status: "held", reason: null },
        { status: "failed", reason: "The platform refused it: simulated rejection" },
        { status: "scheduled", reason: null },
        { status: "awaiting_person", reason: null },
      ],
      [
        { id: "a1", display_name: "Main page", platform: "simulated_instagram", status: "expired" },
        { id: "a2", display_name: "Other", platform: "simulated_x", status: "connected" },
      ],
      "/o/1/b/2",
    );
    expect(items.map((i) => i.text)).toEqual([
      "2 publications are held: The Simulated Instagram sign-in expired: reconnect it, then reschedule.",
      "1 publication failed: The platform refused it: simulated rejection",
      "1 post waits for a person to post by hand.",
      "The Main page (Simulated Instagram) sign-in expired: reconnect it, then reschedule what it held.",
    ]);
    expect(items.map((i) => i.href)).toEqual([
      "/o/1/b/2/studio/publishing",
      "/o/1/b/2/studio/publishing",
      "/o/1/b/2/studio/publishing",
      "/o/1/b/2/integrations",
    ]);
  });

  it("is empty when nothing waits", () => {
    expect(attentionItems([{ status: "published" }], [], "/b")).toEqual([]);
  });
});
