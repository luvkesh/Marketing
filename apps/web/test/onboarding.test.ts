import { describe, expect, it } from "vitest";

import { CATEGORIES } from "@/lib/objectives";
import {
  COUNTRIES,
  adAccountShown,
  adPlatformLabel,
  QUICK_GOALS,
  STEPS,
  competitorLogoPath,
  domainOf,
  lookNotNeeded,
  logoSourcesOf,
  instagramHandleOf,
  nextStep,
  nextTwelveMonths,
  previousStep,
  progressOf,
  setupCountries,
  setupProgress,
  stepOf,
  stepsLeft,
  spendAnswer,
} from "@/lib/onboarding";

describe("guided setup", () => {
  it("shows Google Ads IDs with dashes and leaves Meta IDs as they are", () => {
    expect(adAccountShown("google_ads", "1234567890")).toBe("123-456-7890");
    expect(adAccountShown("meta_ads", "1234567890")).toBe("1234567890");
    expect(adPlatformLabel("google_ads")).toBe("Google Ads");
  });

  it("walks the steps in order and ends on the summary", () => {
    expect(STEPS.map((s) => s.key)).toEqual(["start", "business", "website", "goals", "competitors", "ads", "accounts"]);
    expect(stepOf(undefined)).toBe("start");
    expect(stepOf("nonsense")).toBe("start");
    expect(nextStep("start")).toBe("business");
    expect(stepOf("done")).toBe("done");
    expect(nextStep("business")).toBe("website");
    expect(nextStep("website")).toBe("goals");
    expect(nextStep("competitors")).toBe("ads");
    expect(nextStep("accounts")).toBe("done");
    expect(previousStep("start")).toBeNull();
    expect(previousStep("business")).toBe("start");
    expect(previousStep("goals")).toBe("website");
    expect(previousStep("done")).toBe("accounts");
  });

  it("reads progress from the saved data, counting only connected accounts", () => {
    const empty = progressOf({ profile: null, objectives: [], competitors: [], adAccounts: [], accounts: [] });
    // Your ads is optional: a business that runs no ads is not told it has a step left.
    expect(stepsLeft(empty)).toBe(6);
    // The first step saves only the website and Instagram: the business step is not done yet.
    const started = progressOf({
      profile: { content: { instagram: "acme.travel" } },
      objectives: [],
      competitors: [],
      adAccounts: [],
      accounts: [],
    });
    expect([started.start, started.business]).toEqual([true, false]);
    const some = progressOf({
      profile: { content: { business_category: "Travel agency" } },
      objectives: [{}],
      competitors: [],
      adAccounts: [{}],
      accounts: [{ status: "revoked" }],
      scan: { applied_at: null },
    });
    expect(some).toEqual({ start: false, business: true, website: false, goals: true, competitors: false, ads: true, accounts: false });
    expect(progressOf({ profile: null, objectives: [], competitors: [], adAccounts: [], accounts: [], scan: { applied_at: "2026-12-19T00:00:00Z" } }).website).toBe(true);
    expect(
      progressOf({ profile: null, objectives: [], competitors: [{}], adAccounts: [], accounts: [{ status: "connected" }] })
        .accounts,
    ).toBe(true);
  });

  it("does not count a practice (demo) account as connected", () => {
    const base = { profile: null, objectives: [], competitors: [], adAccounts: [] };
    expect(progressOf({ ...base, accounts: [{ status: "connected", data_realm: "demo" }] }).accounts).toBe(false);
    expect(
      progressOf({ ...base, accounts: [{ status: "connected", data_realm: "demo" }, { status: "connected", data_realm: "live" }] }).accounts,
    ).toBe(true);
    const all = setupProgress({ ...base, accounts: [{ status: "connected", data_realm: "demo" }] });
    expect(all.steps.find((s) => s.key === "accounts")?.state).toBe("todo");
  });

  it("does not hold Your look open when the website could not be read", () => {
    const profile = { content: { business_category: "Bakery", website: "example.com", instagram: null } };
    const base = { profile, objectives: [], competitors: [], adAccounts: [], accounts: [] };
    const failed = setupProgress({ ...base, read: { status: "failed" } });
    expect(failed.steps.find((s) => s.key === "website")?.state).toBe("not_needed");
    expect(lookNotNeeded({ ...base, read: { status: "failed" } })).toBe("unreadable");
    expect(lookNotNeeded({ ...base, read: { status: "read" }, scan: { applied_at: null, status: "failed" } })).toBe("unreadable");
    // Still reading, or read and waiting to be ticked: still to do.
    expect(lookNotNeeded({ ...base, read: { status: "reading" }, scan: { applied_at: null, status: "failed" } })).toBeNull();
    expect(setupProgress({ ...base, read: { status: "read" }, scan: { applied_at: null, status: "scanned" } }).steps.find((s) => s.key === "website")?.state).toBe("todo");
    expect(lookNotNeeded({ ...base, read: { status: "failed" }, scan: { applied_at: "2026-12-01T00:00:00Z" } })).toBeNull();
  });

  it("offers only goal kinds and currencies the API accepts", () => {
    for (const g of QUICK_GOALS) expect(CATEGORIES).toContain(g.category);
    for (const c of COUNTRIES) {
      expect(c.code).toMatch(/^[A-Z]{2}$/);
      expect(c.currency).toMatch(/^[A-Z]{3}$/);
    }
    expect(new Set(COUNTRIES.map((c) => c.code)).size).toBe(COUNTRIES.length);
  });

  it("offers the business's own country in setup even when it is not a common one", () => {
    expect(setupCountries("GB")).toBe(COUNTRIES);
    const de = setupCountries("DE");
    expect(de[0]).toEqual({ code: "DE", name: "Germany", currency: "EUR" });
    expect(de.length).toBe(COUNTRIES.length + 1);
    expect(setupCountries("ZZ")).toBe(COUNTRIES);
  });

  it("dates goals for the next twelve months, India time", () => {
    // 31 Dec 20:00 UTC is already 1 Jan in India.
    expect(nextTwelveMonths(new Date("2026-12-31T20:00:00Z"), "Asia/Kolkata")).toEqual({ start: "2027-01-01", end: "2027-12-31" });
    // A December sign-up gets a full year, not the last days of this one.
    expect(nextTwelveMonths(new Date("2026-12-19T10:00:00Z"), "Asia/Kolkata")).toEqual({ start: "2026-12-19", end: "2027-12-18" });
    expect(nextTwelveMonths(new Date("2028-02-29T10:00:00Z"), "Asia/Kolkata")).toEqual({ start: "2028-02-29", end: "2029-02-28" });
  });

  it("turns what people paste into a domain, or refuses it", () => {
    expect(domainOf("https://www.Example.com/flights?x=1")).toBe("example.com");
    expect(domainOf("makemytrip.com")).toBe("makemytrip.com");
    expect(domainOf("shop.example.co.in/")).toBe("shop.example.co.in");
    expect(domainOf("")).toBeNull();
    expect(domainOf("not a site")).toBeNull();
    expect(domainOf("localhost")).toBeNull();
    expect(domainOf("example.com:8080")).toBeNull();
    expect(domainOf("user@example.com")).toBeNull();
    expect(domainOf("10.0.0.1")).toBeNull();
  });

  it("turns an Instagram link or @name into a username", () => {
    expect(instagramHandleOf("@Acme.Travel")).toBe("acme.travel");
    expect(instagramHandleOf("https://www.instagram.com/acme_travel/")).toBe("acme_travel");
    expect(instagramHandleOf("instagram.com/acme")).toBe("acme");
    expect(instagramHandleOf("two words")).toBeNull();
    expect(instagramHandleOf("")).toBeNull();
  });
});

describe("setupProgress", () => {
  const none = { profile: null, objectives: [], competitors: [], adAccounts: [], accounts: [] };

  it("starts at the first step when nothing is done, and says nothing was started", () => {
    const p = setupProgress(none);
    expect(p.next).toBe("start");
    expect(p.started).toBe(false);
    expect([p.left, p.total]).toEqual([6, 6]);
    expect(p.steps.map((s) => s.state)).toEqual(["todo", "todo", "todo", "todo", "todo", "optional", "todo"]);
  });

  it("picks up at the first step not done", () => {
    const p = setupProgress({ ...none, profile: { content: { website: "acme.example", business_category: "Bakery" } }, objectives: [{}] });
    expect(p.next).toBe("website");
    expect(p.started).toBe(true);
    expect(p.steps.find((s) => s.key === "goals")).toMatchObject({ state: "done", done: true });
  });

  it("can be finished without a website and without ads", () => {
    const p = setupProgress({
      ...none,
      profile: { content: { instagram: "acme", business_category: "Bakery" } },
      objectives: [{}],
      competitors: [{}],
      accounts: [{ status: "connected" }],
    });
    expect(p.steps.find((s) => s.key === "website")).toMatchObject({ state: "not_needed", done: true });
    expect(p.steps.find((s) => s.key === "ads")).toMatchObject({ state: "optional", done: false, optional: true });
    expect(p.left).toBe(0);
    expect(p.next).toBe("done");
  });

  it("asks for the look once a website is given, and counts ads once added", () => {
    const p = setupProgress({ ...none, profile: { content: { website: "acme.example", instagram: "acme" } }, adAccounts: [{}] });
    expect(p.steps.find((s) => s.key === "website")?.state).toBe("todo");
    expect(p.steps.find((s) => s.key === "ads")?.state).toBe("done");
  });
});

describe("spendAnswer", () => {
  const form = (value?: string) => {
    const f = new FormData();
    if (value !== undefined) f.set("marketing_budget_summary", value);
    return f;
  };

  it("clears the answer when 'Not sure yet' is posted", () => {
    expect(spendAnswer(form(""), "₹1L–₹5L")).toBeNull();
  });

  it("saves a new answer, and keeps the old one only when the field is not on the form", () => {
    expect(spendAnswer(form("₹5L+"), "₹1L–₹5L")).toBe("₹5L+");
    expect(spendAnswer(form(), "₹1L–₹5L")).toBe("₹1L–₹5L");
    expect(spendAnswer(form(), undefined)).toBeNull();
  });
});

describe("logoSourcesOf", () => {
  it("reads the logo from the company's own site, phone icon first", () => {
    expect(logoSourcesOf("https://www.MakeMyTrip.com/flights")).toEqual([
      "https://makemytrip.com/apple-touch-icon.png",
      "https://makemytrip.com/favicon.ico",
    ]);
  });
  it("tries the logo the home page declares first, through this app", () => {
    const path = competitorLogoPath("o 1", "b1", "c1");
    expect(path).toBe("/o/o%201/b/b1/competitors/c1/logo");
    expect(logoSourcesOf("rival.com", path)[0]).toBe(path);
    expect(logoSourcesOf(null, path)).toEqual([]);
  });
  it("gives nothing for a missing or broken address, so the stand-in picture shows", () => {
    expect(logoSourcesOf(null)).toEqual([]);
    expect(logoSourcesOf("")).toEqual([]);
    expect(logoSourcesOf("not a site")).toEqual([]);
    expect(logoSourcesOf("javascript:alert(1)")).toEqual([]);
  });
});
