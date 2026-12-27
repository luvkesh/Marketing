import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

let currency = "USD";
const posted: string[] = [];
vi.mock("next/cache", () => ({ revalidatePath: () => undefined }));
vi.mock("next/navigation", () => ({
  redirect: () => undefined,
  useRouter: () => ({ refresh: () => {}, replace: () => {}, push: () => {} }),
  usePathname: () => "/o/o/b/b/payment-links",
  useSearchParams: () => new URLSearchParams(),
  useParams: () => ({}),
}));
vi.mock("@/lib/preferences-server", () => ({ defaultCurrency: async () => currency }));
const reads: Record<string, unknown> = {
  "/api/v1/me": { memberships: [{ organization_id: "o", role: "owner" }] },
  "/api/v1/orgs/{org_id}/brands/{brand_id}/payment-payee": null,
  "/api/v1/orgs/{org_id}/brands/{brand_id}/payment-links": [],
  "/api/v1/orgs/{org_id}/brands/{brand_id}/payment-provider": { last_event: null, secret_made_at: null, events: ["qr_code.credited"], webhook_url: "https://x.example/hook" },
};
vi.mock("@/lib/api", () => ({
  data: (r: { data: unknown }) => r.data,
  api: async () => ({
    GET: async (url: string) => ({ data: reads[url] }),
    POST: async (url: string) => (posted.push(url), { data: { id: "l" } }),
  }),
}));

import { makeLink } from "@/app/o/[org]/b/[brand]/payment-links/actions";
import PaymentLinks from "@/app/o/[org]/b/[brand]/payment-links/page";

beforeEach(() => {
  posted.length = 0;
});

describe("payment links are UPI in rupees only (D05)", () => {
  const page = async () => renderToStaticMarkup(await PaymentLinks({ params: Promise.resolve({ org: "o", brand: "b" }) }));

  it("a business in another currency is told so and offered no link in rupees", async () => {
    currency = "USD";
    const html = await page();
    expect(html).toContain("For UPI payments in Indian rupees only");
    expect(html).toContain("US Dollar (USD)");
    expect(html).not.toContain("Amount in rupees");
    expect(html).not.toContain("Save UPI ID");
    expect(html).not.toContain("Count payments by themselves with Razorpay");
    const form = new FormData();
    form.set("name", "Poster");
    form.set("placement", "whatsapp");
    form.set("amount", "49.99");
    expect((await makeLink("o", "b", {}, form)).error).toMatch(/Indian rupees only/);
    expect(posted).toEqual([]);
  });

  it("a business in rupees sees the forms as before", async () => {
    currency = "INR";
    const html = await page();
    expect(html).not.toContain("For UPI payments in Indian rupees only");
    expect(html).toContain("Save UPI ID");
  });
});
