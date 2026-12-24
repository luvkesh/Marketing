import { Input, Textarea } from "@mos/ui";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { lengthProblem } from "../../../packages/ui/src/textarea";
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
