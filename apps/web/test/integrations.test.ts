import { describe, expect, it } from "vitest";

import { problemState } from "@/lib/form";
import {
  directlyConnectable,
  platformLabel,
  providerLabel,
  signInMessage,
  signInOpen,
  statusLabel,
  statusTone,
  syncSummary,
  tokenConnectable,
  platformBrand,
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
    expect(defaultWindow(new Date("2026-12-13T23:30:00Z"))).toEqual({
      start: "2026-11-13",
      end: "2026-12-12",
    });
    expect(defaultWindow(new Date("2026-03-01T00:10:00Z"), 7)).toEqual({
      start: "2026-02-22",
      end: "2026-02-28",
    });
  });

  it("summarises sync runs", () => {
    expect(syncSummary({ created: true, written: 300, unchanged: 0 })).toBe(
      "Synced: stored 300 new or changed numbers.",
    );
    expect(syncSummary({ created: true, written: 1, unchanged: 1200 })).toBe(
      "Synced: stored 1 new or changed number; 1,200 numbers were unchanged.",
    );
    expect(syncSummary({ created: false, written: 0, unchanged: 0 })).toMatch(
      /^Already synced/,
    );
    const comments = {
      created: true,
      written: 0,
      unchanged: 0,
      comments_new: 4,
    };
    expect(syncSummary(comments, "post_comments")).toBe(
      "Synced: read 4 new comments into Community.",
    );
    // WhatsApp messages go to the Inbox, not the numbers: the count says what was kept.
    expect(
      syncSummary(
        { created: true, written: 0, unchanged: 0, comments_new: 2 },
        "messages",
      ),
    ).toBe("Synced: read 2 new messages into the Inbox.");
    expect(
      syncSummary(
        { created: true, written: 3, unchanged: 0, comments_new: 1 },
        "messages",
      ),
    ).toBe(
      "Synced: read 1 new message into the Inbox; stored 3 new or changed numbers.",
    );
    expect(
      syncSummary(
        { created: true, written: 0, unchanged: 0, reviews_new: 5 },
        "reviews",
      ),
    ).toBe("Synced: read 5 new reviews.");
  });
});

describe("integration problems", () => {
  it("lists the gateway's reasons", () => {
    const state = problemState({
      status: 403,
      code: "action_not_allowed",
      title: "Forbidden",
      detail: {
        action_request_id: "r1",
        reasons: [
          { step: "pause", code: "paused", message: "Paused for this brand" },
        ],
      },
    });
    expect(state).toEqual({
      error:
        "Your controls (pauses, AI permissions, rules or budgets) did not allow this.",
      details: ["Paused for this brand"],
    });
  });

  it("says when to retry after a rate limit", () => {
    const state = problemState({
      status: 429,
      code: "rate_limited",
      title: "Too Many Requests",
      detail: { retry_after_seconds: 29.2 },
    });
    expect(state.details).toEqual(["Try again in 30 seconds."]);
  });
});

describe("directlyConnectable", () => {
  it("offers the ID form only for platforms without a sign-in", () => {
    const connectors = [
      { platform: "simulated_social", connectable: true, sign_in: null },
      { platform: "ga4", connectable: true, sign_in: "google" },
      { platform: "meta", connectable: false, sign_in: "meta" },
      // Connected from the site it reads instead.
      {
        platform: "simulated_web_vitals",
        connectable: true,
        sign_in: null,
        web_vitals: true,
      },
      // Connected by pasting a token instead.
      {
        platform: "mastodon",
        connectable: true,
        sign_in: null,
        token_sign_in: { fields: [] },
      },
    ];
    expect(directlyConnectable(connectors).map((c) => c.platform)).toEqual([
      "simulated_social",
    ]);
    expect(tokenConnectable(connectors).map((c) => c.platform)).toEqual([
      "mastodon",
    ]);
  });
});

describe("platform sign-ins", () => {
  it("names providers", () => {
    expect(providerLabel("google")).toBe("Google");
    expect(providerLabel("meta")).toBe("Facebook");
    expect(providerLabel("linkedin")).toBe("Linkedin");
  });

  it("explains why a sign-in ended, never echoing the provider's text", () => {
    expect(signInMessage("access_denied")).toBe(
      "You did not allow access, so nothing was connected.",
    );
    expect(signInMessage("sign_in_declined")).toBe(
      signInMessage("access_denied"),
    );
    expect(signInMessage("scope_missing")).toMatch(/allow all of them/);
    expect(signInMessage("TransientError: <script>")).toBe(
      "The sign-in did not work. Start again from Connected accounts.",
    );
    expect(signInMessage(null)).toBeNull();
  });

  it("is open for choosing accounts only while signed in and not expired", () => {
    const now = new Date("2026-12-13T10:00:00Z");
    expect(
      signInOpen(
        { status: "signed_in", expires_at: "2026-12-13T10:30:00Z" },
        now,
      ),
    ).toBe(true);
    expect(
      signInOpen(
        { status: "signed_in", expires_at: "2026-12-13T09:59:59Z" },
        now,
      ),
    ).toBe(false);
    expect(
      signInOpen({ status: "failed", expires_at: "2026-12-13T10:30:00Z" }, now),
    ).toBe(false);
  });
});

describe("platformBrand", () => {
  it("names each sign-in platform's logo", () => {
    expect(platformBrand("ga4")).toBe("google_analytics");
    expect(platformBrand("facebook_pages")).toBe("facebook");
    expect(platformBrand("search_console")).toBe("search_console");
    expect(platformBrand("instagram")).toBe("instagram");
  });
});
