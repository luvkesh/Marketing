import { buttonVariants } from "@mos/ui";
import { describe, expect, it } from "vitest";

describe("public pages (round three, f2)", () => {
  it("lets a button hold a long name the business wrote, wrapping inside it (t2-2)", () => {
    const wrapped = buttonVariants({ variant: "secondary", wrap: true }).split(" ");
    expect(wrapped).toContain("whitespace-normal");
    expect(wrapped).toContain("h-auto");
    expect(wrapped).not.toContain("whitespace-nowrap");
    expect(wrapped).not.toContain("h-10");
    expect(wrapped).not.toContain("shrink-0");
    // Other buttons keep their usual height (they too wrap a label too long for the card).
    const plain = buttonVariants({ variant: "secondary" }).split(" ");
    expect(plain).toContain("min-h-10");
    expect(plain).not.toContain("h-auto");
  });
});

describe("addresses with a broken %-escape (t2-1)", () => {
  it("shows a public link's not-found card, or the app's not-found page, instead of a 500", async () => {
    const { brokenAddressRewrite } = await import("@/lib/broken-address");
    expect(brokenAddressRewrite("/pay/%E0%A4")).toBe("/pay/gone");
    expect(brokenAddressRewrite("/pay/links/%ZZ")).toBe("/pay/gone");
    expect(brokenAddressRewrite("/l/%E0%A4")).toBe("/pay/gone");
    expect(brokenAddressRewrite("/invitations/%E0%A4/x")).toBe("/_broken-address");
    expect(brokenAddressRewrite("/pay/%25")).toBeNull();
    expect(brokenAddressRewrite("/pay/abc%20d")).toBeNull();
    expect(brokenAddressRewrite("/o/x/b/y")).toBeNull();
  });
});

describe("unknown links and pages (t2-4, t2-10, t1-10)", () => {
  const read = async (path: string) => (await import("node:fs")).readFileSync(new URL(`../${path}`, import.meta.url), "utf8");

  it("sends a dead short address or tracked link to the styled not-found card, not plain text", async () => {
    for (const path of ["app/l/[code]/route.ts", "app/pay/go/[token]/route.ts"]) {
      const src = await read(path);
      expect(src).not.toContain("text/plain");
      expect(src).toContain('"/pay/gone"');
    }
    expect(await read("app/pay/gone/page.tsx")).toContain("notFound()");
    expect(await read("app/pay/not-found.tsx")).toContain("This link does not work");
  });

  it("answers an unknown payment link or link page with a 404", async () => {
    expect(await read("app/pay/[token]/page.tsx")).toMatch(/if \(!found\) notFound\(\);/);
    expect(await read("app/pay/links/[token]/page.tsx")).toMatch(/if \(!found\) notFound\(\);/);
  });
});
