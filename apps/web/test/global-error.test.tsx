import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", async (original) => ({ ...(await original<object>()), usePathname: () => "/" }));

import GlobalError from "@/app/global-error";

describe("app/global-error.tsx (t1-15)", () => {
  it("brings its own html and body and shows the app's error screen", () => {
    const html = renderToStaticMarkup(<GlobalError error={Object.assign(new Error("x"), { digest: "7" })} retry={() => undefined} />);
    expect(html).toMatch(/^<html lang="en-IN">(<head><\/head>)?<body/);
    expect(html).toContain("Try again");
    expect(html).toContain("tell support this reference");
  });
});
