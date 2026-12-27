import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { LocalMoment } from "@/components/local-moment";
import { phoneExample, phoneHint } from "@/lib/countries";
import { day } from "@/lib/research";

const read = (path: string) => readFileSync(fileURLToPath(new URL(`../${path}`, import.meta.url)), "utf8");

const posted: { body: unknown }[] = [];
let country = "AE";
vi.mock("next/navigation", () => ({ redirect: () => undefined }));
vi.mock("@/lib/api", () => ({
  api: async () => ({
    GET: async () => ({ data: { country }, response: new Response(null, { status: 200 }) }),
    POST: async (_path: string, init: { body: unknown }) => {
      posted.push({ body: init.body });
      return { data: { id: "b1" }, response: new Response(null, { status: 201 }) };
    },
  }),
}));

const form = (fields: Record<string, string>) => {
  const data = new FormData();
  for (const [name, value] of Object.entries(fields)) data.set(name, value);
  return data;
};

beforeEach(() => {
  posted.length = 0;
});

describe("dates on the business's clock (D10)", () => {
  it("writes a research day in the brand's zone", () => {
    const late = "2026-12-17T20:00:00Z";
    expect(day(late, "America/New_York")).toBe("17 Dec 2026");
    expect(day(late, "Asia/Dubai")).toBe("18 Dec 2026");
    expect(read("app/o/[org]/b/[brand]/research/search-queries/[report]/page.tsx")).toContain(
      "day(r.computed_at, timeZone)",
    );
  });

  it("shows an invitation's expiry with its zone named, the reader's own once in the browser", () => {
    const html = renderToStaticMarkup(<LocalMoment iso="2026-12-17T20:00:00Z" />);
    expect(html).toContain('dateTime="2026-12-17T20:00:00Z"');
    expect(html).toContain("(UTC)");
    expect(read("app/invitations/[org]/[invitation]/page.tsx")).not.toContain("Asia/Kolkata");
  });

  it("formats plan days in the brand's zone and AI search check days as the calendar day they are", () => {
    const plan = read("app/o/[org]/b/[brand]/plan/plan-choices.tsx");
    expect(plan).toContain("dateOnly(request.created_at, timeZone)");
    expect(plan).not.toMatch(/toLocaleDateString\("en-IN", \{ dateStyle: "medium" \}\)/);
    expect(read("app/o/[org]/b/[brand]/ai-search/page.tsx")).toContain('month: "short", timeZone: "UTC"');
  });

  it("falls back to the country's zone, not India's, on the stop page", () => {
    const stop = read("app/o/[org]/stop/page.tsx");
    expect(stop).toContain("zoneFor(organization.country)");
    expect(stop).not.toContain('"Asia/Kolkata"');
  });

  it("starts a business's first brand in its country's zone", async () => {
    const { addBrand } = await import("@/app/o/[org]/brands/new/actions");
    country = "AE";
    await addBrand({}, form({ org: "o1", name: "Gulf" }));
    expect((posted[0]!.body as { timezone: string }).timezone).toBe("Asia/Dubai");
    await addBrand({}, form({ org: "o1", name: "Copy", timezone: "Europe/London" }));
    expect((posted[1]!.body as { timezone: string }).timezone).toBe("Europe/London");
  });
});

describe("examples from the business's own country (D15)", () => {
  it("keeps India's example for India and gives others their own", () => {
    expect(phoneHint("IN")).toBe("With the country code, such as +91 98765 43210.");
    expect(phoneHint("AE")).toBe("With the country code, such as +971 50 123 4567.");
    expect(phoneHint("US")).toBe("With the country code, such as +1 202 555 0123.");
    expect(phoneHint("DE")).toBe("With the country code, such as +49 for Germany.");
    expect(phoneHint(null)).toBe("With the country code, starting with +.");
    expect(phoneExample("gb")).toBe("+44 7700 900123");
    expect(phoneExample("XX")).toBeNull();
  });

  it("names no Indian number or zone to every business", () => {
    for (const path of [
      "app/o/[org]/b/[brand]/approvals/page.tsx",
      "lib/form.ts",
      "lib/second-step.ts",
      "components/own-sign-in.tsx",
    ]) {
      expect(read(path), path).not.toContain("+91 98765 43210");
    }
    expect(read("app/o/[org]/b/[brand]/policies/page.tsx")).not.toContain("For example Asia/Kolkata");
  });
});
