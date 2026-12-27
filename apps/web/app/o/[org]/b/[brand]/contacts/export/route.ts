import { NextResponse } from "next/server";

import { api } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { apiFilter, filterOf } from "@/lib/contacts";
import { todayIn } from "@/lib/when";

/**
 * The contacts the list's filters cover, as a CSV file to download (owners and admins:
 * the API refuses everyone else). The file has the import's columns, so it can be imported
 * again, and is never cached.
 */
export async function GET(request: Request, { params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const url = new URL(request.url);
  const filter = filterOf({
    q: url.searchParams.get("q") ?? undefined,
    tag: url.searchParams.get("tag") ?? undefined,
    reach: url.searchParams.get("reach") ?? undefined,
    data: url.searchParams.get("data") ?? undefined,
  });
  const client = await api(`/o/${org}/b/${brand}/contacts`);
  const result = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts/export", {
    params: { path: { org_id: org, brand_id: brand }, query: apiFilter(filter) },
    parseAs: "arrayBuffer",
  });
  const status = result.response.status;
  if (status !== 200 || !result.data) {
    const why =
      status === 403
        ? "Only your Super Admin and admins can download contacts."
        : status === 413
          ? "Too many contacts to download at once (50,000 is the most). Narrow the search first."
          : "The contacts could not be downloaded. Try again.";
    return new NextResponse(why, { status, headers: { "Content-Type": "text/plain; charset=utf-8" } });
  }
  // The brand's own day, as the rest of the page shows it (not UTC's, a day behind before 05:30 IST).
  const day = todayIn(await brandTimeZone(org, brand));
  return new NextResponse(result.data, {
    status: 200,
    headers: {
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition": `attachment; filename="contacts-${day}.csv"`,
      "Cache-Control": "no-store",
    },
  });
}
