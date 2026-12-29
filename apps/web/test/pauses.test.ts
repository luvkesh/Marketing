import { describe, expect, it } from "vitest";

import { translator } from "@/lib/i18n";
import {
  CHANNEL_PATTERN,
  channelKey,
  forBrand,
  type Pause,
  pauseBadge,
  pauseMessage,
  pauseState,
  pauseStatus,
  scopeLabel,
} from "@/lib/pauses";

const names = (id: string) => ({ "b-1": "Main", "b-2": "Second" })[id];

function pause(scope_type: Pause["scope_type"], brand_id: string | null = null, scope_key: string | null = null): Pause {
  return {
    id: `${scope_type}-${brand_id}-${scope_key}`,
    scope_type,
    brand_id,
    scope_key,
    reason: "incident",
    activated_by: "u-1",
    activated_at: "2026-12-13T10:00:00Z",
    released_by: null,
    released_at: null,
    release_reason: null,
    pause_platform: false,
  };
}

describe("pause switches", () => {
  it("names what each pause covers", () => {
    expect(scopeLabel(pause("org"), names)).toBe("Whole organization");
    expect(scopeLabel(pause("brand", "b-1"), names)).toBe("Brand Main");
    expect(scopeLabel(pause("department", null, "organic_social"), names)).toBe("Social posts department in every brand");
    expect(scopeLabel(pause("channel", "b-2", "instagram"), names)).toBe("Instagram channel in Second");
    expect(scopeLabel(pause("campaign", "b-9", "c-1"), names)).toBe("Campaign c-1 in another brand");
  });

  it("badges each pause by what it stops in this brand", () => {
    expect(pauseBadge(pause("org"), "b-1")).toEqual({ tone: "danger", label: "Stops the whole organization" });
    expect(pauseBadge(pause("brand", "b-1"), "b-1")).toEqual({ tone: "danger", label: "Stops this brand" });
    expect(pauseBadge(pause("department", "b-1", "organic_social"), "b-1")).toEqual({ tone: "warning", label: "Stops part of this brand" });
    expect(pauseBadge(pause("channel", null, "instagram"), "b-1")).toEqual({ tone: "warning", label: "Stops part of this brand" });
    expect(pauseBadge(pause("brand", "b-2"), "b-1")).toEqual({ tone: "neutral", label: "Other brand" });
  });

  it("says on every page whether agents can act in this brand", () => {
    expect(pauseStatus({ global_pause: false, pauses: [] }, "b-1")).toEqual({ tone: "neutral", label: "AI is on" });
    const other = pause("brand", "b-2");
    expect(pauseStatus({ global_pause: false, pauses: [other] }, "b-1").label).toBe("AI is on");
    const channel = pause("channel", null, "instagram");
    expect(pauseStatus({ global_pause: false, pauses: [other, channel] }, "b-1")).toEqual({
      tone: "warning",
      label: "Partly paused: 1 pause",
    });
    expect(pauseStatus({ global_pause: false, pauses: [channel, pause("brand", "b-1")] }, "b-1").label).toBe(
      "Paused: this brand",
    );
    expect(pauseStatus({ global_pause: false, pauses: [pause("org"), channel] }, "b-1").label).toBe(
      "Paused: whole organization",
    );
    expect(pauseStatus({ global_pause: true, pauses: [] }, "b-1")).toEqual({ tone: "danger", label: "Paused: whole platform" });
    expect(forBrand([other, channel], "b-1")).toEqual([channel]);
  });

  it("confirms only known outcomes", () => {
    expect(pauseMessage("paused")).toMatch(/Nothing new starts there/);
    expect(pauseMessage(["released"])).toMatch(/The AI can act there again/);
    expect(pauseMessage("x")).toBeNull();
  });
});

describe("a typed channel", () => {
  it("lets a capital or a stray space through and sends the lower-case key", () => {
    const field = new RegExp(`^(?:${CHANNEL_PATTERN})$`);
    expect(field.test("Instagram ")).toBe(true);
    expect(field.test("insta gram")).toBe(false);
    expect(channelKey(" Instagram ")).toBe("instagram");
  });
});

describe("the top bar's pause status in the person's language", () => {
  it("names the same state in Hindi", () => {
    const hi = translator("hi-IN");
    const on = pauseState({ global_pause: false, pauses: [] }, "b-1");
    expect(hi(on.key, { n: on.n })).toBe("AI चालू है");
    const two = pauseState({ global_pause: false, pauses: [pause("channel", null, "a"), pause("channel", null, "b")] }, "b-1");
    expect(two).toEqual({ tone: "warning", key: "pause.partly.many", n: 2 });
    expect(hi(two.key, { n: two.n })).toBe("कुछ हिस्सा रुका: 2 रोक");
    expect(hi("shell.search")).toBe("खोजें…");
    expect(hi("shell.ask")).toBe("चीफ़ मो");
  });
});
