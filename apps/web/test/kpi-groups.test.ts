import { describe, expect, it } from "vitest";

import { groupKpis } from "@/lib/kpi-groups";

const kpi = (name: string, category: string) => ({ name, category });

describe("groupKpis", () => {
  it("groups in the order people reach for, names A to Z inside", () => {
    const groups = groupKpis([
      kpi("Website sessions", "traffic"),
      kpi("Revenue", "revenue"),
      kpi("Ad spend", "revenue"),
      kpi("Organic sessions", "traffic"),
    ]);
    expect(groups).toEqual([
      { label: "Sales and money", items: [kpi("Ad spend", "revenue"), kpi("Revenue", "revenue")] },
      { label: "Website visits", items: [kpi("Organic sessions", "traffic"), kpi("Website sessions", "traffic")] },
    ]);
  });
  it("keeps a category it does not know, last", () => {
    const groups = groupKpis([kpi("New thing", "brand_new"), kpi("Revenue", "revenue")]);
    expect(groups.map((g) => g.label)).toEqual(["Sales and money", "Other"]);
  });
  it("names a registry number by its plain name, as everywhere else", () => {
    const [group] = groupKpis([{ key: "cac", name: "Customer acquisition cost", category: "efficiency" }]);
    expect(group?.items[0]?.name).toBe("Cost to win a customer");
  });
  it("leaves out empty groups", () => {
    expect(groupKpis([])).toEqual([]);
  });
});

describe("numbers built on credited sales", () => {
  it("are the registry's KPIs that need an attribution model and window", async () => {
    const { readdirSync, readFileSync } = await import("node:fs");
    const { join } = await import("node:path");
    const { CREDITED_KPIS, creditingContext } = await import("@/lib/kpi-names");
    const dir = join(__dirname, "../../api/src/mos/measurement/kpis");
    const needing = readdirSync(dir)
      .filter((f) => f.endsWith(".yaml"))
      .map((f) => readFileSync(join(dir, f), "utf8"))
      .filter((y) => /^requires_context:/m.test(y))
      .map((y) => /^key: (\S+)/m.exec(y)![1]);
    expect(new Set(needing)).toEqual(new Set(CREDITED_KPIS));
    expect(creditingContext("roas", "last_touch", 30)).toEqual({
      attribution_model: "last_touch",
      attribution_window: "30 days before each order",
    });
    expect(creditingContext("ctr", "last_touch", 30)).toEqual({});
  });
});
