import { NextResponse } from "next/server";

import { api } from "@/lib/api";
import { windowOf } from "@/lib/commercial";
import { moneyCsv } from "@/lib/comparisons";
import { defaultCurrency } from "@/lib/preferences-server";
import { modelOf, realmOf } from "@/lib/sales";

/**
 * The Money page as a CSV file: every figure against the period before, per campaign, then
 * sales per ad channel, the spend split, AI use, customers and money from payment links.
 */
export async function GET(request: Request, { params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const url = new URL(request.url);
  const days = windowOf(url.searchParams.get("days") ?? undefined);
  const data_realm = realmOf(url.searchParams.get("data") ?? undefined);
  const model = modelOf(url.searchParams.get("model") ?? undefined);
  const client = await api(`/o/${org}/b/${brand}/money`);
  const path = { org_id: org, brand_id: brand };
  const [compared, campaigns, summary, currency] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/commercial/compare", {
      params: { path, query: { days, data_realm } },
    }),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/commercial/campaigns", {
      params: { path, query: { days, data_realm, model } },
    }),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/commercial", {
      params: { path, query: { days, data_realm } },
    }),
    defaultCurrency(client, org),
  ]);
  if (!compared.data || !campaigns.data || !summary.data) {
    const status = !compared.data ? compared.response.status : !campaigns.data ? campaigns.response.status : summary.response.status;
    return new NextResponse("Not available", { status });
  }
  // Payments recorded against payment links are real money, so sample numbers have none; the
  // same days as the numbers above, as on the page.
  const links =
    data_realm === "demo"
      ? null
      : await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/payment-links-summary", {
          params: { path, query: { first_day: compared.data.first_day, last_day: compared.data.last_day } },
        });
  if (links && !links.data) return new NextResponse("Not available", { status: links.response.status });
  const name = `money-${compared.data.first_day}-to-${compared.data.last_day}${data_realm === "demo" ? "-demo" : ""}.csv`;
  return new NextResponse(moneyCsv(compared.data, campaigns.data, currency, summary.data, links?.data ?? null), {
    headers: {
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition": `attachment; filename="${name}"`,
      "Cache-Control": "no-store",
    },
  });
}
