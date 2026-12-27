import { describe, expect, it } from "vitest";

import { formatMetric } from "@/lib/metrics";
import {
  type VitalsReading,
  addressLabel,
  metricOf,
  pagePath,
  problemUrl,
  pagesFrom,
  rating,
  readingReason,
  readingWhen,
  sentence,
  shown,
  valueFor,
} from "@/lib/vitals";

const ok = (kpi: string, value: string, unit = "milliseconds") => ({ kpi, status: "ok" as const, value, unit, reason: null });
const none = (kpi: string, reason: string) => ({ kpi, status: "unavailable" as const, value: null, unit: "milliseconds", reason });

function reading(values: VitalsReading["values"], extra: Partial<VitalsReading> = {}): VitalsReading {
  return { form_factor: "phone", values, as_of: null, first_date: null, analysed_at: null, sync_run_id: null, ...extra };
}

describe("Core Web Vitals", () => {
  it("knows each KPI's metric, field or lab", () => {
    expect(metricOf("field_lcp_p75_phone")).toBe("lcp");
    expect(metricOf("field_cls_p75_desktop")).toBe("cls");
    expect(metricOf("lab_tbt_phone")).toBe("tbt");
    expect(metricOf("email_delivery_rate")).toBeNull();
  });

  it("rates field numbers with Google's thresholds, and never lab runs", () => {
    expect(rating(ok("field_lcp_p75_phone", "2500"))).toBe("good");
    expect(rating(ok("field_lcp_p75_phone", "2501"))).toBe("needs_improvement");
    expect(rating(ok("field_lcp_p75_phone", "4001"))).toBe("poor");
    expect(rating(ok("field_inp_p75_desktop", "200"))).toBe("good");
    expect(rating(ok("field_inp_p75_desktop", "500"))).toBe("needs_improvement");
    expect(rating(ok("field_inp_p75_desktop", "501"))).toBe("poor");
    expect(rating(ok("field_cls_p75_phone", "0.10", "score"))).toBe("good");
    expect(rating(ok("field_cls_p75_phone", "0.25", "score"))).toBe("needs_improvement");
    expect(rating(ok("field_cls_p75_phone", "0.26", "score"))).toBe("poor");
    // A lab run is one test load: not rated against thresholds made for real users.
    expect(rating(ok("lab_lcp_phone", "9000"))).toBeNull();
    expect(rating(none("field_lcp_p75_phone", "Chrome has too few visits"))).toBeNull();
  });

  it("shows values in their unit, and says when there is none", () => {
    expect(formatMetric("2400", "milliseconds", null)).toBe("2,400 ms");
    expect(shown(ok("field_lcp_p75_phone", "2400"))).toBe("2,400 ms");
    expect(shown(ok("field_cls_p75_phone", "0.08", "score"))).toBe("0.08");
    expect(shown(none("lab_tbt_phone", "No lab run yet."))).toBe("unavailable");
    expect(shown(undefined)).toBe("unavailable");
    const r = reading([ok("field_lcp_p75_phone", "2400"), ok("field_inp_p75_phone", "180")]);
    expect(valueFor(r, "inp")?.value).toBe("180");
    expect(valueFor(r, "cls")).toBeUndefined();
  });

  it("labels addresses and what each reading covers", () => {
    const origin = "https://shop.example";
    expect(addressLabel(origin, { url: origin, kind: "origin", field: [], lab: [] })).toBe("Whole site");
    expect(addressLabel(origin, { url: `${origin}/flights`, kind: "page", field: [], lab: [] })).toBe("/flights");
    expect(addressLabel(origin, { url: `${origin}/`, kind: "page", field: [], lab: [] })).toBe("/");
    const when = (iso: string) => `at ${iso}`;
    expect(readingWhen(reading([], { first_date: "2026-11-16", as_of: "2026-12-13" }), "field", when)).toBe(
      "16 Nov 2026 to 13 Dec 2026",
    );
    expect(readingWhen(reading([]), "field", when)).toBe("Not read yet");
    expect(readingWhen(reading([], { analysed_at: "2026-12-14T09:30:00Z" }), "lab", when)).toBe(
      "Run at 2026-12-14T09:30:00Z",
    );
    expect(readingWhen(reading([]), "lab", when)).toBe("No lab run yet");
  });

  it("gives one reason when every number is missing for the same one", () => {
    const why = "Chrome has too few visits to report this (as of 2026-12-13).";
    expect(readingReason(reading([none("field_lcp_p75_phone", why), none("field_inp_p75_phone", why)]))).toBe(why);
    expect(readingReason(reading([none("field_lcp_p75_phone", why), ok("field_inp_p75_phone", "180")]))).toBeNull();
    expect(readingReason(reading([none("field_lcp_p75_phone", why), none("field_inp_p75_phone", "Other")]))).toBeNull();
  });

  it("reads tracked pages one per line", () => {
    expect(pagesFrom(" /flights\n\n/hotels\r\n/flights \n")).toEqual(["/flights", "/hotels"]);
    expect(pagesFrom("")).toEqual([]);
    expect(sentence("that page is not on https://x")).toBe("That page is not on https://x");
  });

  it("shows Hindi and emoji page addresses as typed", () => {
    const origin = "https://example.in";
    expect(pagePath(origin, `${origin}/%E0%A4%B9%E0%A5%8B%E0%A4%9F%E0%A4%B2`)).toBe("/होटल");
    expect(pagePath(origin, `${origin}/%E0%A4`)).toBe("/%E0%A4");
    expect(pagePath(origin, origin)).toBe("/");
  });

  it("names the address a page problem is about", () => {
    expect(problemUrl({ url: "https://other.example/x" })).toBe("https://other.example/x");
    expect(problemUrl(null)).toBeNull();
    expect(problemUrl(["x"])).toBeNull();
  });
});
