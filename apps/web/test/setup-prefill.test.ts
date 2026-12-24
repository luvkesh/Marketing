import type { Schemas } from "@mos/api-client";
import { describe, expect, it } from "vitest";

import {
  AI_WAIT_MS,
  type AiAnswers,
  aiDrafting,
  businessPrefill,
  competitorIdeas,
  filledBy,
  flagOf,
  instagramPrefill,
  kindWords,
  readingStart,
  SLOW_READ_MS,
  spendChoice,
  spendStops,
  suggestedGoals,
} from "../lib/setup-prefill";

type Found = Schemas["BrandScanFoundOut"];

const page = "https://trips.example/";
const found = (over: Partial<Found> = {}): Found => ({
  name: { text: "Trips", page },
  tagline: { text: "Holidays made simple", page },
  description: { text: "Flights, hotels and holidays across India.", page },
  colors: [],
  fonts: [],
  logos: [],
  images: [],
  products: [],
  socials: [],
  languages: [],
  kinds: [],
  countries: [],
  stylesheets_read: 0,
  ...over,
});
const product = (name: string, currency: string | null = "INR") => ({
  key: name,
  name,
  description: null,
  image: null,
  sku: null,
  url: null,
  price_minor: currency ? 100 : null,
  currency,
  page,
});

describe("setup pre-fill from the website scan", () => {
  it("fills every business answer it can from the scan and marks it as from the site", () => {
    const filled = businessPrefill(
      null,
      found({
        kinds: ["TravelAgency", "Organization"],
        languages: ["en", "hi", "xx"],
        countries: ["IN", "ZZ"],
        products: [product("Goa", "AED")],
        socials: [
          { platform: "whatsapp", url: "https://wa.me/1" },
          { platform: "app_store", url: "https://apps.apple.com/x" },
          { platform: "google_play", url: "https://play.google.com/x" },
        ],
      }),
    );
    expect(filled.business_category).toEqual({ value: "Travel agency", fromSite: true });
    expect(filled.industry).toEqual({ value: "Travel", fromSite: true });
    expect(filled.products_and_services_summary.value).toBe("Flights, hotels and holidays across India.");
    expect(filled.business_models).toEqual({ value: ["b2c"], fromSite: true });
    // Only countries the step offers; a product price in AED adds the Emirates.
    expect(filled.countries).toEqual({ value: ["IN", "AE"], fromSite: true });
    expect(filled.languages).toEqual({ value: ["English", "Hindi"], fromSite: true });
    expect(filled.sales_channels).toEqual({ value: ["Website", "WhatsApp", "Mobile app"], fromSite: true });
  });

  it("never overwrites what the person saved, and keeps countries already added", () => {
    const filled = businessPrefill(
      { business_category: "Bakery", languages: ["Tamil"], business_models: ["b2b"] },
      found({ kinds: ["TravelAgency"], languages: ["en"], countries: ["AE"] }),
      ["QA"],
    );
    expect(filled.business_category).toEqual({ value: "Bakery", fromSite: false });
    expect(filled.languages).toEqual({ value: ["Tamil"], fromSite: false });
    expect(filled.business_models).toEqual({ value: ["b2b"], fromSite: false });
    expect(filled.countries).toEqual({ value: ["QA"], fromSite: false });
  });

  it("without a scan, asks with sensible starting answers and claims nothing came from the site", () => {
    const filled = businessPrefill(null, null);
    expect(filled.business_category).toEqual({ value: "", fromSite: false });
    expect(filled.countries).toEqual({ value: ["IN"], fromSite: false });
    expect(filled.languages).toEqual({ value: ["English"], fromSite: false });
    expect(filled.sales_channels.value).toEqual([]);
  });

  it("ticks the business's own country, not India, when nothing says where they sell", () => {
    expect(businessPrefill(null, null, [], null, "GB").countries).toEqual({ value: ["GB"], fromSite: false });
    expect(businessPrefill(null, null, ["AE"], null, "GB").countries).toEqual({ value: ["AE"], fromSite: false });
  });

  it("names products when the site has no description, and a type it doesn't know in words", () => {
    const filled = businessPrefill(
      null,
      found({ description: null, kinds: ["Organization", "BicycleStore"], products: ["A", "B", "C", "D", "E"].map((n) => product(n, null)) }),
    );
    expect(filled.products_and_services_summary.value).toBe("A, B, C and 2 more");
    expect(filled.business_category.value).toBe("Bicycle store");
    expect(filled.industry.value).toBe("");
    expect(filled.business_models.value).toEqual([]);
    expect(kindWords("CafeOrCoffeeShop")).toBe("Cafe or coffee shop");
  });

  it("takes the Instagram username given, else the one the site links to", () => {
    expect(instagramPrefill({ instagram: "mine" }, null)).toEqual({ value: "mine", fromSite: false });
    const linked = found({ socials: [{ platform: "instagram", url: "https://www.instagram.com/Trips.India/" }] });
    expect(instagramPrefill(null, linked)).toEqual({ value: "trips.india", fromSite: true });
    expect(instagramPrefill(null, found())).toEqual({ value: "", fromSite: false });
  });

  it("suggests goals from what the site shows", () => {
    expect(suggestedGoals(found({ products: [product("Goa")] }), [])).toEqual(["More sales", "Get better known"]);
    expect(suggestedGoals(found({ socials: [{ platform: "whatsapp", url: "https://wa.me/1" }] }), ["b2b"])).toEqual([
      "More enquiries",
      "Get better known",
    ]);
  });

  it("suggests no goals when no website was read", () => {
    expect(suggestedGoals(null, [])).toEqual([]);
    // Answers the person typed are not a website read: still nothing ticked for them.
    expect(suggestedGoals(null, ["b2c", "b2b"])).toEqual([]);
  });

  it("draws flags and spend stops", () => {
    expect(flagOf("IN")).toBe("🇮🇳");
    expect(flagOf("in")).toBe("");
    const inr = spendStops("INR");
    expect(inr[0]).toEqual({ value: "", label: "Not sure yet" });
    expect(inr).toHaveLength(6);
    expect(inr[5]!.value).toMatch(/^More than .+ a month$/);
  });
});

const answers = (over: Partial<AiAnswers> = {}): AiAnswers => ({
  summary: "A travel agency for India.",
  business_category: "Online travel agency",
  industry: "Travel",
  products_and_services_summary: "Flights and holidays.",
  business_models: ["b2c", "nonsense"],
  countries: ["IN", "JP"],
  languages: ["English", "Hindi"],
  sales_channels: ["Website", "WhatsApp"],
  unique_selling_propositions: ["No hidden fees"],
  goals: ["More sales", "Go viral"],
  competitors: [
    { name: "MakeMyTrip", domain: "makemytrip.com", why: "Same customers" },
    { name: "Yatra", domain: "yatra.com", why: "Same routes" },
  ],
  citations: [],
  gaps: [],
  confidence: "medium",
  warnings: [],
  ...over,
});

describe("setup pre-fill from the AI team", () => {
  it("prefers the AI team's answers to the scan's, and the person's to both", () => {
    const filled = businessPrefill({ industry: "Holidays" }, found(), [], answers());
    expect(filled.business_category).toEqual({ value: "Online travel agency", fromSite: true, byAi: true });
    expect(filled.industry).toEqual({ value: "Holidays", fromSite: false });
    // Only the ways of selling and countries setup offers.
    expect(filled.business_models.value).toEqual(["b2c"]);
    expect(filled.countries).toEqual({ value: ["IN"], fromSite: true, byAi: true });
    expect(filled.unique_selling_propositions.value).toEqual(["No hidden fees"]);
    expect(filledBy(filled.industry, filled.business_category)).toBe("ai");
    expect(filledBy(filled.industry)).toBeNull();
    const scanOnly = businessPrefill(null, found(), [], null);
    expect(filledBy(scanOnly.products_and_services_summary)).toBe("site");
  });

  it("suggests the AI team's goals from setup's list", () => {
    expect(suggestedGoals(found(), ["b2c"], answers())).toEqual(["More sales"]);
    expect(suggestedGoals(found(), ["b2c"], answers({ goals: [] }))).toContain("Get better known");
  });

  it("offers competitor ideas not on the list yet", () => {
    const left = competitorIdeas(answers(), [{ name: "makemytrip", website: null }, { name: "Other", website: "https://www.yatra.com/" }]);
    expect(left).toEqual([]);
    expect(competitorIdeas(answers(), []).map((c) => c.name)).toEqual(["MakeMyTrip", "Yatra"]);
    expect(competitorIdeas(null, [])).toEqual([]);
  });

  it("waits a few minutes at most for the answers of this read", () => {
    const created = new Date("2026-12-20T06:00:00Z");
    const draft = {
      id: "d",
      site_read_id: "r",
      status: "drafting" as const,
      reason: null,
      answers: null,
      created_at: created.toISOString(),
      finished_at: null,
    };
    expect(aiDrafting(draft, "r", new Date(created.getTime() + 1_000))).toBe(true);
    expect(aiDrafting(draft, "other", new Date(created.getTime() + 1_000))).toBe(false);
    expect(aiDrafting(draft, "r", new Date(created.getTime() + AI_WAIT_MS))).toBe(false);
    expect(aiDrafting({ ...draft, status: "proposed" }, "r", created)).toBe(false);
    expect(aiDrafting(null, "r", created)).toBe(false);
  });
});

describe("setup answers the person saved", () => {
  it("keeps a list saved empty once the business step was saved", () => {
    const saved = businessPrefill({ business_category: "Bakery", languages: [], sales_channels: [], business_models: [] }, null);
    expect(saved.languages.value).toEqual([]);
    expect(saved.sales_channels.value).toEqual([]);
    expect(saved.business_models.value).toEqual([]);
    // Never answered: English is offered.
    expect(businessPrefill({ languages: [] }, null).languages.value).toEqual(["English"]);
  });

  it("keeps a saved spend that is none of the slider's stops", () => {
    const aed = spendStops("AED")[2]!.value;
    const { stops, index } = spendChoice("INR", aed);
    expect(stops[index]!.value).toBe(aed);
    expect(stops).toHaveLength(spendStops("INR").length + 1);
    const inr = spendStops("INR")[3]!.value;
    expect(spendChoice("INR", inr)).toEqual({ stops: spendStops("INR"), index: 3 });
    expect(spendChoice("INR", null).index).toBe(0);
  });
});

describe("the reading screen", () => {
  type Read = Schemas["ResearchSiteReadOut"];
  const read = (over: Partial<Read>): Read =>
    ({
      id: "r1",
      domain: "acme.example",
      status: "requested",
      created_at: "2026-12-22T10:00:00Z",
      pages: { requested: 0, captured: 0, refused: 0, failed: 0 },
      pages_listed: null,
      ...over,
    }) as Read;
  const at = (ms: number) => new Date(new Date("2026-12-22T10:00:00Z").getTime() + ms);

  it("ticks the website as found only once a page came back", () => {
    expect(readingStart(read({}), at(10_000))).toEqual({ found: false, slow: false });
    expect(readingStart(read({ status: "reading" }), at(10_000)).found).toBe(true);
    expect(readingStart(read({ pages_listed: 4 }), at(10_000)).found).toBe(true);
    expect(readingStart(null, at(0))).toEqual({ found: false, slow: false });
  });

  it("says it is still trying after a while", () => {
    expect(readingStart(read({}), at(SLOW_READ_MS + 1)).slow).toBe(true);
    expect(readingStart(read({ status: "reading" }), at(SLOW_READ_MS + 1)).slow).toBe(false);
  });
});
