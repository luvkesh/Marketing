import type { Schemas } from "@mos/api-client";
import { describe, expect, it } from "vitest";

import { businessPrefill, flagOf, instagramPrefill, kindWords, spendStops, suggestedGoals } from "../lib/setup-prefill";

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
    expect(suggestedGoals(null, [])).toEqual(["Get better known"]);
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
