import { describe, expect, it } from "vitest";

import { problemState } from "@/lib/form";
import { directlyConnectable, platformLabel, statusTone, syncSummary } from "@/lib/integrations";
import { defaultWindow } from "@/lib/periods";

describe("integrations helpers", () => {
  it("labels platforms", () => {
    expect(platformLabel("simulated_social")).toBe("Simulated social");
    expect(platformLabel("ga4")).toBe("Google Analytics 4");
  });

  it("never colours a revoked account as healthy", () => {
    expect(statusTone("connected")).toBe("success");
    expect(statusTone("expired")).toBe("warning");
    expect(statusTone("error")).toBe("danger");
    expect(statusTone("revoked")).toBe("neutral");
  });

  it("defaults to the last 30 complete days", () => {
    expect(defaultWindow(new Date("2026-12-13T23:30:00Z"))).toEqual({ start: "2026-11-13", end: "2026-12-12" });
    expect(defaultWindow(new Date("2026-03-01T00:10:00Z"), 7)).toEqual({ start: "2026-02-22", end: "2026-02-28" });
  });

  it("summarises sync runs", () => {
    expect(syncSummary({ created: true, written: 300, unchanged: 0 })).toBe("Synced: stored 300 new or changed numbers.");
    expect(syncSummary({ created: true, written: 1, unchanged: 1200 })).toBe(
      "Synced: stored 1 new or changed number; 1,200 numbers were unchanged.",
    );
    expect(syncSummary({ created: false, written: 0, unchanged: 0 })).toMatch(/^Already synced/);
  });
});

describe("integration problems", () => {
  it("lists the gateway's reasons", () => {
    const state = problemState({
      status: 403,
      code: "action_not_allowed",
      title: "Forbidden",
      detail: { action_request_id: "r1", reasons: [{ step: "pause", code: "paused", message: "Paused for this brand" }] },
    });
    expect(state).toEqual({ error: "The Action Gateway did not allow this.", details: ["Paused for this brand"] });
  });

  it("says when to retry after a rate limit", () => {
    const state = problemState({ status: 429, code: "rate_limited", title: "Too Many Requests", detail: { retry_after_seconds: 29.2 } });
    expect(state.details).toEqual(["Try again in 30 seconds."]);
  });
});

describe("directlyConnectable", () => {
  it("offers the ID form only for platforms without a sign-in", () => {
    const connectors = [
      { platform: "simulated_social", connectable: true, sign_in: null },
      { platform: "ga4", connectable: true, sign_in: "google" },
      { platform: "meta", connectable: false, sign_in: "meta" },
    ];
    expect(directlyConnectable(connectors).map((c) => c.platform)).toEqual(["simulated_social"]);
  });
});
