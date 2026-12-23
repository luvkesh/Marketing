import { describe, expect, it } from "vitest";

import { problemState } from "@/lib/form";
import {
  accountIdHint,
  connectOffers,
  directlyConnectable,
  platformBrings,
  platformLabel,
  platformLogo,
  providerLabel,
  signInMessage,
  signInOpen,
  signInPick,
  statusLabel,
  statusTone,
  syncSummary,
  syncWindow,
  tokenConnectable,
  syncWindowError,
} from "@/lib/integrations";
import { defaultWindow } from "@/lib/periods";

describe("integrations helpers", () => {
  it("labels platforms", () => {
    expect(platformLabel("simulated_social")).toBe("Simulated social");
    expect(platformLabel("simulated_wordpress")).toBe("Simulated WordPress");
    expect(platformLabel("simulated_email")).toBe("Simulated email");
    expect(platformLabel("amazon_ses")).toBe("Amazon SES");
    expect(platformLabel("ga4")).toBe("Google Analytics 4");
    expect(platformLabel("search_console")).toBe("Google Search Console");
    expect(platformLabel("facebook_pages")).toBe("Facebook Pages");
    expect(platformLabel("instagram")).toBe("Instagram");
  });

  it("never colours a revoked account as healthy", () => {
    expect(statusTone("connected")).toBe("success");
    expect(statusTone("expired")).toBe("warning");
    expect(statusTone("error")).toBe("danger");
    expect(statusTone("revoked")).toBe("neutral");
    expect(statusLabel("revoked")).toBe("Disconnected");
    expect(statusLabel("expired")).toBe("Sign-in expired");
    expect(statusLabel("paused_by_platform")).toBe("paused by platform");
  });

  it("defaults to the last 30 complete days", () => {
    expect(defaultWindow(new Date("2026-12-13T23:30:00Z"))).toEqual({ start: "2026-11-13", end: "2026-12-12" });
    expect(defaultWindow(new Date("2026-03-01T00:10:00Z"), 7)).toEqual({ start: "2026-02-22", end: "2026-02-28" });
    // 01:00 IST on 23 Dec is still 22 Dec in UTC: in the brand's zone the window ends on 22 Dec (w1-5).
    expect(defaultWindow(new Date("2026-12-22T19:30:00Z"), 30, "Asia/Kolkata")).toEqual({ start: "2026-11-23", end: "2026-12-22" });
    expect(defaultWindow(new Date("2026-12-22T19:30:00Z"))).toEqual({ start: "2026-11-22", end: "2026-12-21" });
  });

  it("reads a WhatsApp account up to today, and numbers up to yesterday", () => {
    const now = new Date("2026-12-22T18:30:00Z");
    expect(syncWindow(["messages", "message_templates"], now, "2026-12-23")).toEqual({ start: "2026-11-24", end: "2026-12-23" });
    expect(syncWindow(["message_templates", "messages"], now, "2026-12-22")).toEqual({ start: "2026-11-23", end: "2026-12-22" });
    expect(syncWindow(["daily_metrics"], now, "2026-12-22")).toEqual({ start: "2026-11-22", end: "2026-12-21" });
  });

  it("counts days in the business's time zone, as Money does", () => {
    // 19:45 UTC on 22 Dec is 1:15 am on 23 Dec in Kolkata: 22 Dec is the last full day there.
    const now = new Date("2026-12-22T19:45:00Z");
    expect(defaultWindow(now, 30, "Asia/Kolkata")).toEqual({ start: "2026-11-23", end: "2026-12-22" });
    expect(defaultWindow(now, 30)).toEqual({ start: "2026-11-22", end: "2026-12-21" });
    // Behind UTC: 2:00 UTC on 1 Mar is still 28 Feb in New York.
    expect(defaultWindow(new Date("2026-03-01T02:00:00Z"), 7, "America/New_York")).toEqual({ start: "2026-02-21", end: "2026-02-27" });
  });

  it("summarises sync runs", () => {
    expect(syncSummary({ created: true, written: 300, unchanged: 0 })).toBe("Synced: stored 300 new or changed numbers.");
    expect(syncSummary({ created: true, written: 0, unchanged: 0 }, "message_templates")).toBe(
      "Synced: read the templates and Meta's review from WhatsApp.",
    );
    expect(syncSummary({ created: false, written: 0, unchanged: 0 }, "message_templates")).toMatch(/same templates/);
    expect(syncSummary({ created: true, written: 1, unchanged: 1200 })).toBe(
      "Synced: stored 1 new or changed number; 1,200 numbers were unchanged.",
    );
    expect(syncSummary({ created: false, written: 0, unchanged: 0 })).toMatch(/^Already synced/);
    const comments = { created: true, written: 0, unchanged: 0, comments_new: 4 };
    expect(syncSummary(comments, "post_comments")).toBe("Synced: read 4 new comments into Comments & messages.");
    // WhatsApp messages go to the Inbox, not the numbers: the count says what was kept.
    expect(syncSummary({ created: true, written: 0, unchanged: 0, comments_new: 2 }, "messages")).toBe(
      "Synced: read 2 new customer messages into the Inbox, and the delivery updates for your broadcasts.",
    );
    expect(syncSummary({ created: true, written: 3, unchanged: 0, comments_new: 1 }, "messages")).toBe(
      "Synced: read 1 new customer message into the Inbox, and the delivery updates for your broadcasts; stored 3 new or changed numbers.",
    );
    expect(syncSummary({ created: false, written: 0, unchanged: 0 }, "messages")).toBe(
      "Already synced: WhatsApp returned the same customer messages and delivery updates as last time.",
    );
    expect(syncSummary({ created: true, written: 0, unchanged: 0, reviews_new: 5 }, "reviews")).toBe("Synced: read 5 new reviews.");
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
    expect(state).toEqual({
      error: "Your controls (pauses, AI permissions, rules or budgets) did not allow this.",
      details: ["Paused: nothing new starts here until the pause is lifted."],
    });
    const ruled = problemState({
      status: 403,
      code: "action_not_allowed",
      title: "Forbidden",
      detail: { reasons: [{ step: "policy", code: "rule:accounts", message: "No new accounts" }] },
    });
    expect(ruled.details).toEqual(["One of your rules: No new accounts"]);
    expect(problemState({ status: 409, code: "paused", title: "actions are paused at brand scope" }).error).toBe(
      "Paused: nothing new starts here until the pause is lifted.",
    );
  });

  it("says a request a rule sent for approval waits on Approvals (t5-02)", () => {
    const state = problemState({
      status: 409,
      code: "approval_requested",
      title: "sent for approval; it waits on Approvals",
      detail: { reasons: [{ step: "policy", code: "rule:accounts", message: "Connecting needs a yes" }] },
    });
    expect(state.error).toMatch(/^Sent for approval/);
    expect(state.error).toMatch(/press the same button again/);
    expect(state.details).toEqual(["One of your rules asks for a yes: Connecting needs a yes"]);
  });

  it("gives the platform's own reason when it refused a connection", () => {
    const state = problemState({
      status: 422,
      code: "connection_failed",
      // The API's own shape (integrations/service.py): a fixed title, the platform's reason in the detail.
      title: "the platform did not accept the connection",
      detail: "email sending isn't set up for this app yet",
    });
    expect(state).toEqual({ error: "The platform did not accept the connection.", details: ["Email sending isn't set up for this app yet."] });
  });

  it("says when to retry after a rate limit", () => {
    const state = problemState({ status: 429, code: "rate_limited", title: "Too Many Requests", detail: { retry_after_seconds: 29.2 } });
    expect(state.details).toEqual(["Try again in 30 seconds."]);
  });
});

describe("Account ID hint", () => {
  it("follows the platform picked", () => {
    expect(accountIdHint({ platform: "amazon_ses" })).toContain("region:sending domain:configuration set");
    expect(accountIdHint({ platform: "simulated_social", simulated: true })).not.toContain("Amazon SES");
    expect(accountIdHint({ platform: "simulated_social", simulated: true })).toContain("demo numbers");
    expect(accountIdHint({ platform: "telegram" })).toBe("The platform's own ID for the page or account.");
  });
});

describe("directlyConnectable", () => {
  it("offers the ID form only for platforms without a sign-in", () => {
    const connectors = [
      { platform: "simulated_social", connectable: true, sign_in: null },
      { platform: "ga4", connectable: true, sign_in: "google" },
      { platform: "meta", connectable: false, sign_in: "meta" },
      // Connected from the site it reads instead.
      { platform: "simulated_web_vitals", connectable: true, sign_in: null, web_vitals: true },
      // Connected by pasting a token instead.
      { platform: "mastodon", connectable: true, sign_in: null, token_sign_in: { fields: [] } },
    ];
    expect(directlyConnectable(connectors).map((c) => c.platform)).toEqual(["simulated_social"]);
    expect(tokenConnectable(connectors).map((c) => c.platform)).toEqual(["mastodon"]);
  });
});

describe("platform sign-ins", () => {
  it("names providers", () => {
    expect(providerLabel("google")).toBe("Google");
    expect(providerLabel("meta")).toBe("Facebook");
    expect(providerLabel("linkedin")).toBe("Linkedin");
  });

  it("explains why a sign-in ended, never echoing the provider's text", () => {
    expect(signInMessage("access_denied")).toBe("You did not allow access, so nothing was connected.");
    expect(signInMessage("sign_in_declined")).toBe(signInMessage("access_denied"));
    expect(signInMessage("scope_missing")).toMatch(/allow all of them/);
    expect(signInMessage("TransientError: <script>")).toBe("The sign-in did not work. Start again from Connected accounts.");
    expect(signInMessage(null)).toBeNull();
  });

  it("is open for choosing accounts only while signed in and not expired", () => {
    const now = new Date("2026-12-13T10:00:00Z");
    expect(signInOpen({ status: "signed_in", expires_at: "2026-12-13T10:30:00Z" }, now)).toBe(true);
    expect(signInOpen({ status: "signed_in", expires_at: "2026-12-13T09:59:59Z" }, now)).toBe(false);
    expect(signInOpen({ status: "failed", expires_at: "2026-12-13T10:30:00Z" }, now)).toBe(false);
  });

  it("names each platform's official logo", () => {
    expect(platformLogo("ga4")).toBe("google_analytics");
    expect(platformLogo("meta_ads")).toBe("meta");
    expect(platformLogo("simulated_whatsapp")).toBe("whatsapp");
    expect(platformLogo("whatsapp_cloud")).toBe("whatsapp");
    expect(platformLogo("search_console")).toBe("search_console");
    expect(platformLogo("amazon_ses")).toBe("amazon_ses");
  });
});

describe("connect tiles", () => {
  const c = (platform: string, connectable: boolean, sign_in: string | null, token = false) => ({
    platform,
    connectable,
    sign_in,
    token_sign_in: token ? { fields: [], how_to: "https://example.test" } : null,
  });

  it("offers sign-in and token platforms, open ones first, best known first", () => {
    const offers = connectOffers([
      c("simulated_social", true, null),
      c("ga4", true, "google"),
      c("facebook_pages", false, "meta"),
      c("telegram", true, null, true),
      c("instagram", false, "meta"),
      c("amazon_ses", true, null),
    ]);
    expect(offers.map((o) => o.platform)).toEqual(["ga4", "telegram", "instagram", "facebook_pages"]);
  });

  it("says what each platform brings and what a sign-in picks", () => {
    expect(platformBrings("ga4")).toBe("Visits, sign-ups and sales on your website.");
    expect(platformBrings("something_new")).toBe("Numbers and posts for this platform.");
    expect(signInPick("facebook_pages")).toBe("Page");
    expect(signInPick("instagram")).toBe("account");
  });
});

describe("syncWindowError", () => {
  it("refuses a reversed range and one that starts after today", () => {
    expect(syncWindowError("2026-12-01", "2026-12-21", "2026-12-22")).toBeNull();
    expect(syncWindowError("2026-12-22", "2026-12-22", "2026-12-22")).toBeNull();
    expect(syncWindowError("2026-12-10", "2026-12-01", "2026-12-22")).toBe("The end date is before the start date.");
    expect(syncWindowError("2027-01-01", "2027-01-05", "2026-12-22")).toBe("The start date is still to come. Pick a day up to today.");
  });
});

describe("measurement source names", () => {
  it("name the platform, never its key, also for sources stored with the key", async () => {
    const { sourceName } = await import("@/lib/integrations");
    expect(sourceName({ name: "Paid social (simulated_meta_ads)", connector: "simulated_meta_ads" })).toBe(
      "Paid social (Simulated Meta Ads)",
    );
    expect(sourceName({ name: "Paid social", connector: "simulated_meta_ads" })).toBe("Paid social (Simulated Meta Ads)");
    expect(sourceName({ name: "Demo page", connector: "simulated_social" })).toBe("Demo page (Simulated social)");
    expect(sourceName({ name: "Uploads", connector: null })).toBe("Uploads");
  });
});
