import { Input, Textarea } from "@mos/ui";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { lengthProblem } from "../../../packages/ui/src/textarea";
import { focusAfterRemoving, PlacePicker, placesIn } from "@/components/place-picker";
import { PostPreview } from "@/components/post-preview";

describe("words people write follow their own direction (B04)", () => {
  it("text inputs and text boxes are dir=auto; numbers and emails are not", () => {
    expect(renderToStaticMarkup(<Input name="a" />)).toContain('dir="auto"');
    expect(renderToStaticMarkup(<Input name="a" type="search" />)).toContain('dir="auto"');
    expect(renderToStaticMarkup(<Input name="a" type="email" />)).not.toContain("dir=");
    expect(renderToStaticMarkup(<Input name="a" type="number" />)).not.toContain("dir=");
    expect(renderToStaticMarkup(<Textarea name="t" />)).toContain('dir="auto"');
  });
  it("a set direction wins, such as from the language being written", () => {
    expect(renderToStaticMarkup(<Textarea name="t" dir="rtl" />)).toContain('dir="rtl"');
    expect(renderToStaticMarkup(<Input name="a" dir="rtl" />)).toContain('dir="rtl"');
  });
  it("the post preview lays each paragraph out by its own text", () => {
    const html = renderToStaticMarkup(
      <PostPreview brandName="SkyCo" channel="linkedin" format="post" copy={{ text: "عرض خاص لفترة محدودة!" }} media={[]} />,
    );
    expect(html).toMatch(/<p dir="auto"[^>]*>عرض خاص/);
  });
});

describe("a text box's limit counts characters as the API does (B07)", () => {
  it("does not hand maxLength to the browser, which counts UTF-16 and cuts emoji in half", () => {
    expect(renderToStaticMarkup(<Textarea name="t" maxLength={600} />)).not.toContain("maxlength");
  });
  it("an emoji is one character; past the limit there is a plain message", () => {
    const family = "👨‍👩‍👧‍👦"; // 7 code points, 11 UTF-16 units
    expect(lengthProblem("a".repeat(593) + family, 600)).toBe("");
    expect(lengthProblem("😀".repeat(600), 600)).toBe("");
    expect(lengthProblem("😀".repeat(601), 600)).toBe("Keep this to 600 characters. It has 601 now.");
    expect(lengthProblem("anything", undefined)).toBe("");
  });
});

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: () => {}, replace: () => {}, push: () => {} }),
  useParams: () => ({}),
  usePathname: () => "/o/o/b/b/studio",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/app/o/[org]/b/[brand]/studio/actions", () => ({
  askTranslationDraft: async () => ({}),
  decideTranslation: async () => ({}),
  writeTranslation: async () => ({}),
}));

describe("each version of a post has its own name (C09) and the text box follows the text (C08)", () => {
  it("names each section by its heading, market included", async () => {
    const { TranslationsPanel } = await import("@/app/o/[org]/b/[brand]/studio/translations-panel");
    const version = (id: string, market: string | null) => ({
      adaptation_id: "a", author_execution_id: null, author_user_id: "u", checks: { checks: {}, passed: true },
      copy: { text: "வணக்கம்" }, created_at: "2026-12-01T00:00:00Z", data_realm: "live", decided_at: null,
      decided_by: null, decision_note: null, id, language: "ta-IN", market_id: market, status: "draft", version: 1,
    });
    const html = renderToStaticMarkup(
      <TranslationsPanel
        org="o" brand="b" adaptation={{ id: "a", copy: { text: "Hello" } }}
        translations={[version("v1", null), version("v2", "m1")]}
        languages={["en-IN", "ta-IN", "ur-IN"]} mainLanguage="en-IN"
        markets={[{ id: "m1", country: "IN", currency: "INR", languages: ["ta-IN"], places: ["IN-TN"], region: "Tamil Nadu", status: "active" }]}
        aiDrafts={{ ai_can_draft: false, runs: [] }} canWrite canApprove={false}
      />,
    );
    const labels = [...html.matchAll(/aria-labelledby="(version-[^"]+)"/g)].map((m) => m[1]);
    expect(labels).toEqual(["version-v1", "version-v2"]);
    expect(html).toMatch(/<h3 id="version-v2"[^>]*>Tamil Nadu, India, /);
    expect(html).toMatch(/<textarea[^>]*dir="auto"[^>]*name="copy_text"|<textarea[^>]*name="copy_text"[^>]*dir="auto"|<textarea dir="auto"[^>]*id="copy_text"/);
  });
});

describe("the place picker", () => {
  it("starts from the business's country, not India (D06)", () => {
    const us = renderToStaticMarkup(<PlacePicker name="locations" legend="Where" country="US" />);
    expect(us).toMatch(/name="locations" value="US"/);
    expect(us).toMatch(/<option value="country" selected="">A country<\/option>/);
    expect(us).toMatch(/<option value="US" selected="">United States<\/option>/);
    const india = renderToStaticMarkup(<PlacePicker name="locations" legend="Where" />);
    expect(india).toMatch(/name="locations" value="IN"/);
    expect(india).toMatch(/<option value="region" selected="">A state in India<\/option>/);
  });
  it("keeps only places inside the market's country when it changes (C12)", () => {
    expect(placesIn(["IN-KL", "IN-MH/Pune"], "NP")).toEqual([]);
    expect(placesIn(["IN-KL", "IN-MH/Pune"], "IN")).toEqual(["IN-KL", "IN-MH/Pune"]);
  });
  it("keeps focus in the list after a place is removed (C17)", () => {
    const button = (name: string) => ({ name, focus: () => undefined });
    const row = (next: string | null, prev: string | null) => ({
      nextElementSibling: next ? { querySelector: () => button(next) } : null,
      previousElementSibling: prev ? { querySelector: () => button(prev) } : null,
    });
    const add = button("add");
    expect(focusAfterRemoving(row("next", "prev"), add)).toMatchObject({ name: "next" });
    expect(focusAfterRemoving(row(null, "prev"), add)).toMatchObject({ name: "prev" });
    expect(focusAfterRemoving(row(null, null), add)).toBe(add);
  });
});
