import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { micProblem } from "@/components/voice-input";
import { ASSISTANT_NAME, ASSISTANT_ROLE } from "@/lib/assistant";
import { NAV } from "@/lib/nav";

const read = (file: string) => readFileSync(new URL(`../${file}`, import.meta.url), "utf8");

describe("Chief MO", () => {
  it("is named once and floats on every brand page, outside the top bar", () => {
    expect(ASSISTANT_NAME).toBe("Chief MO");
    expect(ASSISTANT_ROLE).toBe("your CMO");
    expect(NAV.find((n) => n.segment === "ask")?.label).toBe(ASSISTANT_NAME);
    const shell = read("components/app-shell.tsx");
    const header = shell.slice(shell.indexOf("<header"), shell.indexOf("</header>"));
    expect(header).not.toContain("<AssistantDrawer");
    expect(shell).toContain("<AssistantDrawer");
    expect(read("components/assistant-drawer.tsx")).toContain('className="mos-chief-fab"');
  });

  it("says plainly why the microphone stopped, and nothing when the person simply stopped", () => {
    expect(micProblem("no-speech")).toBeNull();
    expect(micProblem("aborted")).toBeNull();
    expect(micProblem("not-allowed")).toMatch(/Allow it in the address bar/);
    expect(micProblem("audio-capture")).toBe("No microphone was found.");
    expect(micProblem("network")).toMatch(/needs the internet/);
    expect(micProblem("something-new")).toMatch(/type instead/);
  });
});

describe("settings in the chat", () => {
  it("reads a level change in the AI permissions page's words", async () => {
    const { proposalText, SETTING_ACTIONS } = await import("@/lib/assistant");
    expect(
      proposalText({ action: "autonomy.set", args: { level: 3, action_type: "content.publish" }, summary: "s" }),
    ).toBe("Set “Publish content” in this brand to “Ask first”: It goes ahead once someone on your team says yes.");
    expect(proposalText({ action: "autonomy.set", args: { level: 9, action_type: "content.publish" }, summary: "s" })).toBe("s");
    expect(proposalText({ action: "pause.set", args: { scope: "brand", paused: true }, summary: "Pause it." })).toBe("Pause it.");
    expect([...SETTING_ACTIONS].sort()).toEqual(["autonomy.set", "pause.set"]);
  });
});
