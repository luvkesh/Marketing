import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/config", () => ({ config: () => ({ ownSignIn: { apiUrl: "x", apiKey: "x", clientId: "x" } }) }));
vi.mock("@/app/sign-in/reset/reset-form", () => ({
  ResetForm: ({ token }: { token: string }) => <form data-token={token}>password form</form>,
}));
vi.mock("@/components/brand-mark", () => ({
  BrandLogo: () => null,
  WelcomeFrame: ({ children }: { children: React.ReactNode }) => <main>{children}</main>,
}));

import ResetPassword from "@/app/sign-in/reset/page";

const render = async (token?: string) =>
  renderToStaticMarkup(await ResetPassword({ searchParams: Promise.resolve(token === undefined ? {} : { token }) }));

describe("/sign-in/reset (t1-11)", () => {
  it("says a link without its token is not complete, with a way back, instead of the password form", async () => {
    for (const html of [await render(), await render(""), await render("  ")]) {
      expect(html).not.toContain("password form");
      expect(html).toContain("This link isn&#x27;t complete");
      expect(html).toContain('href="/sign-in"');
    }
  });

  it("shows the form for a link with its token", async () => {
    const html = await render("abc123");
    expect(html).toContain('data-token="abc123"');
    expect(html).not.toContain("isn&#x27;t complete");
  });
});
