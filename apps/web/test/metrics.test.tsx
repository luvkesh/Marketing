import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { MetricValue } from "@/components/metric-value";
import {
  CURRENCY_KPIS,
  formatInput,
  formatMetric,
  minorToMajor,
  storedInputs,
  usualLine,
  withDecimals,
  withoutPadding,
} from "@/lib/metrics";

describe("formatMetric", () => {
  it("formats each unit from exact decimal strings", () => {
    expect(formatMetric("4.25", "percent", null)).toBe("4.25%");
    expect(formatMetric("120000", "count", null)).toBe("1,20,000");
    expect(formatMetric("12.40", "currency", "INR")).toBe("₹12.40");
    expect(formatMetric("3.10", "ratio", null)).toBe("3.10×");
    expect(formatMetric("1", "days", null)).toBe("1 day");
    // More digits than a float can hold survive formatting.
    expect(formatMetric("12345678901234567.89", "count", null)).toBe("12,34,56,78,90,12,34,567.89");
  });

  it("converts money inputs from minor units without floats", () => {
    expect(minorToMajor("129950", "INR")).toBe("1299.50");
    expect(minorToMajor("5", "INR")).toBe("0.05");
    expect(minorToMajor("-5", "KWD")).toBe("-0.005");
    expect(minorToMajor("700", "JPY")).toBe("700");
    expect(formatInput("129950", "currency", "INR")).toBe("₹1,299.50");
    expect(formatInput(null, "count", null)).toBe("missing");
  });
});

const render = (props: Partial<Parameters<typeof MetricValue>[0]>) =>
  renderToStaticMarkup(
    <MetricValue value="4.25" status="ok" unit="percent" currency={null} classification="measured" {...props} />,
  );

describe("MetricValue renders every classification", () => {
  it("measured and calculated are solid values", () => {
    expect(render({})).toContain("4.25%");
    const calculated = render({ classification: "calculated" });
    expect(calculated).toContain('data-classification="calculated"');
    expect(calculated).toContain("ƒ");
  });

  it("estimated, forecast and proxy carry a text chip in plain words, not colour alone", () => {
    const estimated = render({ classification: "estimated" });
    expect(estimated).toMatch(/class="[^"]*decoration-dotted[^"]*"[^>]*data-classification="estimated"/);
    expect(estimated).toMatch(/data-slot="term"[^>]*>Estimate</);
    const forecast = render({ classification: "forecast" });
    expect(forecast).toMatch(/class="[^"]*italic[^"]*"[^>]*data-classification="forecast"/);
    expect(forecast).toMatch(/data-slot="term"[^>]*>Forecast</);
    expect(render({ classification: "proxy" })).toMatch(/data-slot="term"[^>]*>Stand-in</);
    expect(render({})).not.toContain('data-slot="term"');
  });

  it("unavailable is a dash with its reason, never zero", () => {
    const html = render({ value: null, status: "unavailable", classification: "unavailable", reason: "no data for this scope and period" });
    expect(html).toContain("—");
    // The engine's reason is shown in plain words.
    expect(html).toContain("Unavailable: No readings for these days.");
    expect(html).not.toMatch(/>0(\.0+)?%?</);
  });

  it("badges demo and provisional numbers", () => {
    const html = render({ realm: "demo", provisional: true });
    expect(html).toContain("Demo data");
    expect(html).toMatch(/data-slot="term"[^>]*>May still change</);
    expect(render({ realm: "live" })).not.toContain("Demo data");
    expect(render({})).not.toContain("May still change");
  });

  it("does not badge a demo value that is unavailable (a \"—\" has no number to mark)", () => {
    expect(render({ realm: "demo", status: "unavailable", value: null })).not.toContain("Demo data");
  });
});

describe("storedInputs", () => {
  it("reads the sums and context a calculation stored", () => {
    expect(
      storedInputs({ observations: ["a", "b"], sums: { clicks: "40", impressions: null }, context: { attribution: "last_click" } }),
    ).toEqual({ sums: [["clicks", "40"], ["impressions", null]], context: [["attribution", "last_click"]] });
    expect(storedInputs({})).toEqual({ sums: [], context: [] });
  });
});

describe("withDecimals", () => {
  it("pads a stored value back to the KPI's decimals without rounding", () => {
    expect(withDecimals("1.7", 2)).toBe("1.70");
    expect(withDecimals("5", 2)).toBe("5.00");
    expect(withDecimals("1.456", 2)).toBe("1.456");
    expect(withDecimals("400", 0)).toBe("400");
    expect(withDecimals(null, 2)).toBeNull();
    expect(withDecimals("1.7", undefined)).toBe("1.7");
  });
});

describe("withoutPadding", () => {
  it("drops the zeros a stored target is padded with, and nothing else", () => {
    expect(withoutPadding("2.500000")).toBe("2.5");
    expect(withoutPadding("900.000000")).toBe("900");
    expect(withoutPadding("0.000000")).toBe("0");
    expect(withoutPadding("-1.250")).toBe("-1.25");
    expect(withoutPadding("1200")).toBe("1200");
    expect(withoutPadding("10.05")).toBe("10.05");
    expect(withoutPadding("not known")).toBe("not known");
  });
});

describe("CURRENCY_KPIS", () => {
  it("lists exactly the registry KPIs whose unit is money", () => {
    const dir = resolve(__dirname, "../../api/src/mos/measurement/kpis");
    const money = new Set(
      readdirSync(dir)
        .filter((f) => f.endsWith(".yaml") && /^unit: currency$/m.test(readFileSync(resolve(dir, f), "utf8")))
        .map((f) => f.replace(/\.v\d+\.yaml$/, "")),
    );
    expect([...CURRENCY_KPIS].sort()).toEqual([...money].sort());
  });
});

describe("usualLine (N2)", () => {
  it("gives the value and both bounds the same decimals", () => {
    expect(usualLine({ value: "31.5", expected_low: "0", expected_high: "28.81", unit: "currency", currency: "INR" })).toBe(
      "₹31.50, usually ₹0.00 to ₹28.81",
    );
    expect(usualLine({ value: "1500", expected_low: "0", expected_high: "1200", unit: "currency", currency: "JPY" })).toBe(
      "¥1,500, usually ¥0 to ¥1,200",
    );
    expect(usualLine({ value: "5", expected_low: "82", expected_high: "118.5", unit: "count", currency: null })).toBe(
      "5.0, usually 82.0 to 118.5",
    );
    expect(usualLine({ value: "5", expected_low: "82", expected_high: "118", unit: "count" })).toBe("5, usually 82 to 118");
  });
});
