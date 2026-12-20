import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import {
  ENTERPRISE,
  GST_BASIS_POINTS,
  PACK_VALID_MONTHS,
  SITE_CREDIT_COSTS,
  SITE_PACKS,
  SITE_PLANS,
  coinStack,
  contactEmail,
  grouped,
  gstPercent,
  rupees,
} from "@/lib/site-pricing";

const YAML = readFileSync(resolve(__dirname, "../../api/src/mos/plans/price_list.v1.yaml"), "utf8");

/** The `- key:` blocks under a top-level list, each as its `name: value` pairs. */
function blocks(section: string): Record<string, string>[] {
  const start = YAML.indexOf(`\n${section}:\n`);
  expect(start).toBeGreaterThan(-1);
  const rest = `\n${YAML.slice(start + section.length + 3)}`;
  const end = rest.search(/\n[a-z_]+:/);
  return (end === -1 ? rest : rest.slice(0, end))
    .split(/\n {2}- /)
    .slice(1)
    .map((b) =>
      Object.fromEntries(
        [...`  ${b}`.matchAll(/^\s+([a-z_]+): (.+)$/gm)].map((m) => [m[1] ?? "", (m[2] ?? "").trim()]),
      ),
    );
}

function top(key: string): string {
  return new RegExp(`^${key}: (.+)$`, "m").exec(YAML)?.[1] ?? "";
}

describe("landing page prices", () => {
  it("are the approved price list's, number for number", () => {
    const plans = blocks("plans").filter((p) => p.key !== "payg");
    expect(
      SITE_PLANS.map((p) => [p.key, p.name, p.priceMonthMinor, p.creditsMonth, p.brands, p.seats, p.postsMonth]),
    ).toEqual(
      plans.map((p) => [
        p.key,
        p.name,
        Number(p.price_month_minor),
        Number(p.credits_month),
        Number(p.brands),
        Number(p.seats),
        Number(p.posts_month),
      ]),
    );
    expect(SITE_PACKS.map((k) => [k.key, k.priceMinor, k.credits])).toEqual(
      blocks("packs").map((k) => [k.key, Number(k.price_minor), Number(k.credits)]),
    );
    expect(String(GST_BASIS_POINTS)).toBe(top("gst_basis_points"));
    expect(String(PACK_VALID_MONTHS)).toBe(top("pack_valid_months"));
    for (const c of SITE_CREDIT_COSTS) {
      expect(new RegExp(`^  ${c.action}: (\\d+)$`, "m").exec(YAML)?.[1]).toBe(String(c.credits));
    }
  });

  it("names for each plan only what the price list gives it", () => {
    const features = Object.fromEntries(blocks("plans").map((p) => [p.key, p.features]));
    expect(features).toMatchObject({
      starter: "[]",
      growth: "[campaigns, ads, insights]",
      scale: "[campaigns, ads, insights, team_tools]",
    });
    const words = (key: string) =>
      (SITE_PLANS.find((p) => p.key === key)?.adds ?? []).map((a) => a.text).join(" ");
    expect(words("starter")).not.toMatch(/campaign|ads|competitor|roles|export/i);
    expect(words("growth")).toMatch(/campaigns/i);
    expect(words("growth")).not.toMatch(/roles|export|saved reports/i);
    expect(words("scale")).toMatch(/roles/i);
  });

  it("has a picture for every plan, line and credit cost, in both sizes", () => {
    const icons = [
      "coins",
      "wallet",
      "users",
      "calendar",
      "gift",
      ENTERPRISE.icon,
      ...ENTERPRISE.adds.map((a) => a.icon),
      ...SITE_PLANS.flatMap((p) => [p.icon, ...p.adds.map((a) => a.icon)]),
      ...SITE_CREDIT_COSTS.map((c) => c.icon),
    ];
    const missing = icons.flatMap((i) =>
      [`${i}.webp`, `sm/${i}.webp`].filter((f) => !existsSync(resolve(__dirname, "../public/art/icons", f))),
    );
    expect(missing).toEqual([]);
  });

  it("marks only Growth as popular and names no price for Enterprise", () => {
    expect(SITE_PLANS.filter((p) => p.popular).map((p) => p.key)).toEqual(["growth"]);
    expect(JSON.stringify(ENTERPRISE)).not.toMatch(/₹|\d/);
  });

  it("writes to the owner's contact address unless a deploy sets another real one", () => {
    expect(contactEmail({})).toBe("enterprise.sales@autogrowx.com");
    expect(contactEmail({ MOS_CONTACT_EMAIL: "sales@example.com" })).toBe("sales@example.com");
    expect(contactEmail({ MOS_CONTACT_EMAIL: "x@y.com?bcc=z@w.com" })).toBe("enterprise.sales@autogrowx.com");
    expect(contactEmail({ MOS_CONTACT_EMAIL: "not an address" })).toBe("enterprise.sales@autogrowx.com");
  });

  it("stacks a gold coin per 1,000 credits and a silver per 250, with a drawn picture for each", () => {
    const stacks = [...SITE_PACKS.map((k) => k.credits), ...SITE_PLANS.map((p) => p.creditsMonth)].map((c) =>
      coinStack(c),
    );
    expect(stacks.map((s) => [s.gold, s.silver])).toEqual([
      [1, 0],
      [2, 3],
      [6, 0],
      [2, 0],
      [6, 2],
      [18, 0],
    ]);
    expect(coinStack(1900).gold).toBe(2);
    expect(stacks.filter((s) => !existsSync(resolve(__dirname, "../public", `.${s.src}`))).map((s) => s.src)).toEqual([]);
    // Taller for more credits.
    expect(coinStack(18000).height).toBeGreaterThan(coinStack(6500).height);
    expect(coinStack(6500).height).toBeGreaterThan(coinStack(2000).height);
  });

  it("writes money and counts the Indian way, with no fractions invented", () => {
    expect(rupees(199900)).toBe("₹1,999");
    expect(rupees(1499900)).toBe("₹14,999");
    expect(rupees(199950)).toBe("₹1,999.50");
    expect(grouped(18000)).toBe("18,000");
    expect(gstPercent()).toBe("18%");
  });
});
