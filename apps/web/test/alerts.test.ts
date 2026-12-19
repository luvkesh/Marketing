import { describe, expect, it } from "vitest";

import { ALERT_KINDS, alertHref, alertsMessage } from "@/lib/alerts";

describe("alerts", () => {
  it("follows only links inside the app", () => {
    expect(alertHref("/o/1/b/2/approvals", "/x")).toBe("/o/1/b/2/approvals");
    expect(alertHref("//evil.example", "/x")).toBe("/x");
    expect(alertHref("https://evil.example", "/x")).toBe("/x");
    expect(alertHref("/\\evil.example", "/x")).toBe("/x");
  });

  it("names every kind in plain words", () => {
    expect(Object.values(ALERT_KINDS).every((v) => v.length > 0)).toBe(true);
    expect(ALERT_KINDS.approval_waiting).toBe("Waiting for your OK");
  });

  it("says what was done", () => {
    expect(alertsMessage("read")).toBe("Marked as read.");
    expect(alertsMessage(["all"])).toBe("Everything is marked as read.");
    expect(alertsMessage("other")).toBeNull();
  });
});
