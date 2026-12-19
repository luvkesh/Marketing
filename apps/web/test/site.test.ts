import { existsSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import robots from "@/app/robots";
import sitemap from "@/app/sitemap";
import { FAQS, FEATURES, PRIVATE_PATHS, SITE_DESCRIPTION, SITE_TITLE, TOUR, jsonLd, siteUrl, structuredData } from "@/lib/site";

describe("landing page search data", () => {
  it("uses the deploy URL and refuses anything that is not a bare origin", () => {
    expect(siteUrl({ MOS_WEB_URL: "https://marketing.example.com/" })).toBe("https://marketing.example.com");
    expect(siteUrl({ MOS_WEB_URL: "javascript:alert(1)" })).toBe("http://localhost:3000");
    expect(siteUrl({})).toBe("http://localhost:3000");
  });

  it("keeps the title and description within what search results show", () => {
    expect(SITE_TITLE.length).toBeLessThanOrEqual(70);
    expect(SITE_DESCRIPTION.length).toBeGreaterThanOrEqual(120);
    expect(SITE_DESCRIPTION.length).toBeLessThanOrEqual(230);
  });

  it("describes the software and every FAQ answer in structured data", () => {
    const data = structuredData("https://marketing.example.com") as { "@graph": { "@type": string }[] };
    const types = data["@graph"].map((n) => n["@type"]);
    expect(types).toEqual(["Organization", "WebSite", "SoftwareApplication", "FAQPage"]);
    const faq = data["@graph"][3] as unknown as { mainEntity: unknown[] };
    expect(faq.mainEntity).toHaveLength(FAQS.length);
    // No invented ratings or customer counts.
    expect(JSON.stringify(data)).not.toMatch(/"(aggregateRating|review|offers)":/);
  });

  it("cannot close its script tag", () => {
    expect(jsonLd({ a: "</script><script>x()</script>" })).not.toContain("</script>");
  });

  it("lets crawlers index the landing page only", () => {
    process.env.MOS_WEB_URL = "https://marketing.example.com";
    const r = robots();
    const rules = Array.isArray(r.rules) ? r.rules[0] : r.rules;
    expect(rules?.allow).toBe("/");
    expect(rules?.disallow).toEqual(PRIVATE_PATHS);
    expect(PRIVATE_PATHS).toEqual(expect.arrayContaining(["/o/", "/admin/", "/auth/"]));
    expect(r.sitemap).toBe("https://marketing.example.com/sitemap.xml");
    expect(sitemap().map((e) => e.url)).toEqual(["https://marketing.example.com/"]);
    delete process.env.MOS_WEB_URL;
  });

  it("has an audio tour that covers every feature in short, honest steps", () => {
    const targets = TOUR.map((s) => s.target);
    expect(new Set(targets).size).toBe(targets.length);
    for (const f of FEATURES) expect(targets).toContain(`feature-${f.art}`);
    for (const step of TOUR) {
      expect(step.say.length).toBeLessThanOrEqual(200);
      expect(step.say).not.toMatch(/\d|guarantee|best|#1|customers love/i);
    }
  });

  it("has a recording of every tour part, made from the words shown", () => {
    const dir = join(__dirname, "..", "public");
    // The words each file was recorded from: change a part's words and it must be recorded again.
    const words = JSON.parse(readFileSync(join(dir, "landing", "tour", "words.json"), "utf8")) as Record<string, string>;
    expect(Object.keys(words).sort()).toEqual(TOUR.map((s) => s.audio).sort());
    for (const step of TOUR) {
      expect(step.audio).toMatch(/^\/landing\/tour\/[a-z-]+\.mp3$/);
      const file = join(dir, step.audio);
      expect(existsSync(file), step.audio).toBe(true);
      // Loaded only when the visitor asks, but still small enough for a phone.
      expect(statSync(file).size, step.audio).toBeLessThan(120_000);
      expect(words[step.audio], step.audio).toBe(step.say);
    }
  });
});
