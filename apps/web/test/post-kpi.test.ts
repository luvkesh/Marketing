import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { goalKpi, KIND_KPI, NEW_POST_KPI, startingKpi } from "@/lib/inspirations";

/**
 * r1-03: one rule for the number a new post is judged by, wherever it is made (the Studio box,
 * Snap a photo, the Campaign creator): the goal's main target, else its kind's number, else
 * NEW_POST_KPI. The API keeps the same table (mos.creative.photo_posts.KIND_KPI).
 */
const api = (path: string) => fileURLToPath(new URL(`../../api/src/mos/${path}`, import.meta.url));
const photoPosts = readFileSync(api("creative/photo_posts.py"), "utf8");
const registry = new Set(
  readdirSync(api("measurement/kpis"))
    .map((f) => /^([a-z0-9_]+)\.v\d+\.yaml$/.exec(f)?.[1])
    .filter((k): k is string => !!k),
);

describe("the number a new post for a goal starts on", () => {
  it("is the goal's main target when it has one, whatever its kind", () => {
    const goal = {
      category: "sales",
      targets: [
        { kpi_key: "sessions", is_primary: false },
        { kpi_key: "qualified_leads", is_primary: true },
      ],
    };
    expect(goalKpi(goal)).toBe("qualified_leads");
    expect(goalKpi({ ...goal, targets: [{ kpi_key: "sessions", is_primary: false }] })).toBe("sessions");
  });

  it("is the number of the goal's kind while it has no target", () => {
    expect(goalKpi({ category: "sales", targets: [] })).toBe("first_party_revenue");
    expect(goalKpi({ category: "lead_generation", targets: [] })).toBe("qualified_leads");
    expect(goalKpi({ category: "website_traffic", targets: [] })).toBe("sessions");
    expect(goalKpi({ category: "brand_awareness", targets: [] })).toBe("unique_reach");
    expect(goalKpi({ category: "other", targets: [] })).toBe(NEW_POST_KPI);
    expect(goalKpi(undefined)).toBe(NEW_POST_KPI);
  });

  it("names only KPIs of the versioned registry, the same table as the API's", () => {
    for (const kpi of [...Object.values(KIND_KPI), NEW_POST_KPI]) expect(registry.has(kpi), kpi).toBe(true);
    const table = /KIND_KPI: Final\[dict\[str, str\]\] = \{([^}]*)\}/.exec(photoPosts)?.[1] ?? "";
    const pairs = Object.fromEntries([...table.matchAll(/"([a-z_]+)": "([a-z0-9_]+)"/g)].map((m) => [m[1], m[2]]));
    expect(pairs).toEqual(KIND_KPI);
    expect(photoPosts).toContain(`DEFAULT_KPI: Final = "${NEW_POST_KPI}"`);
  });

  it("starts the Campaign creator's picker on the goal's number when the picker offers it", () => {
    const offered = [{ id: "er_reach" }, { id: "er_impressions" }, { id: "first_party_revenue" }];
    expect(startingKpi("first_party_revenue", offered)).toBe("first_party_revenue");
    expect(startingKpi("not_offered", offered)).toBe(NEW_POST_KPI);
    expect(startingKpi(undefined, [{ id: "ctr" }])).toBe("ctr");
    expect(startingKpi(undefined, [])).toBe("");
  });
});
