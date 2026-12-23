import { describe, expect, it } from "vitest";

import { ROLE_PERMISSIONS } from "@/lib/roles";
import { visibleNav } from "@/lib/nav";
import { points, rating, reasonText, risksFrom, risksProblem, share, ticked, view, weightsFrom } from "@/lib/opportunities";

describe("opportunities", () => {
  it("is in the navigation for every role, as Ideas in the Plan group after Goals", () => {
    for (const role of ["owner", "viewer"]) {
      const items = visibleNav(ROLE_PERMISSIONS[role]!);
      const segments = items.map((n) => n.segment);
      expect(segments.indexOf("opportunities")).toBe(segments.indexOf("objectives") + 1);
      expect(items.find((n) => n.segment === "opportunities")).toMatchObject({ label: "Ideas", group: "plan" });
    }
  });

  it("shows scores in points and shares as percentages", () => {
    expect(points("72.6")).toBe("72.6");
    expect(points("60")).toBe("60.0");
    expect(points(null)).toBeNull();
    expect(share("0.8500")).toBe("85%");
    expect(share("0.17647059")).toBe("17.6%");
    expect(share("0.5")).toBe("50%");
    expect(share(null)).toBe("-");
  });

  it("explains every unavailable reason, and a fallback", () => {
    expect(reasonText("no_search_demand_data")).toBe("Search demand is not measured yet.");
    expect(reasonText("low_coverage")).toMatch(/under half of the weight/);
    expect(reasonText("something_new")).toBe("Not available.");
    expect(reasonText(null)).toBe("Not available.");
  });

  it("reads ratings, ticks, risks and weights from a form", () => {
    const form = new FormData();
    form.append("effort", "2");
    form.append("risk_level", "");
    form.append("audience_fit", "9");
    form.append("objective", "a");
    form.append("objective", "b");
    form.append("objective", "a");
    form.append("w:effort", "10");
    form.append("w:risk", "0");
    expect(rating(form, "effort")).toBe(2);
    expect(rating(form, "risk_level")).toBeNull();
    expect(rating(form, "audience_fit")).toBeNull();
    expect(ticked(form, "objective")).toEqual(["a", "b"]);
    expect(ticked(form, "segment")).toEqual([]);
    expect(weightsFrom(form)).toEqual({ effort: 10, risk: 0 });
    expect(risksFrom(" Outdated quickly \n\n Competitor overlap ")).toEqual(["Outdated quickly", "Competitor overlap"]);
  });

  it("falls back to the open view", () => {
    expect(view("planned")).toBe("planned");
    expect(view("everything")).toBe("open");
    expect(view(undefined)).toBe("open");
  });
});

describe("risksProblem (bug sweep)", () => {
  it("says plainly when there are too many risks or one is too long", () => {
    expect(risksProblem(["a", "b"])).toBeNull();
    expect(risksProblem(Array.from({ length: 11 }, (_, i) => `r${i}`))).toBe("List at most 10 risks, one per line.");
    expect(risksProblem(["ok", "x".repeat(301)])).toBe("Risk 2 is too long: keep each risk to 300 characters.");
  });
});
