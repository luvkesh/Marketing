import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { BusinessMark } from "@/components/business-mark";

describe("business mark as the server renders it", () => {
  it("shows the letter, with the logo hidden until it has loaded (no broken image without JS)", () => {
    const html = renderToStaticMarkup(<BusinessMark id="01a2" name="acme" logo="/o/01a2/logo" />);
    expect(html).toContain(">A<");
    expect(html).toMatch(/<img[^>]*hidden/);
    expect(html).not.toContain("mos-business-mark-logo");
  });

  it("has no image at all without a logo", () => {
    expect(renderToStaticMarkup(<BusinessMark id="01a2" name="acme" />)).not.toContain("<img");
  });
});
