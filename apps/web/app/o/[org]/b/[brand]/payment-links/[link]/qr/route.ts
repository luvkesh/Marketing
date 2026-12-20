import { NextResponse } from "next/server";

import { api } from "@/lib/api";

const TYPES = { svg: "image/svg+xml", png: "image/png" } as const;

/**
 * A link's QR code, read from the API as the signed-in person. `holds=upi` is the UPI
 * address (for a poster scanned with a UPI app), `holds=page` the link's page;
 * `download=1` saves it as a file.
 */
export async function GET(request: Request, { params }: { params: Promise<{ org: string; brand: string; link: string }> }) {
  const { org, brand, link } = await params;
  const query = new URL(request.url).searchParams;
  const holds = query.get("holds") === "page" ? "page" : "upi";
  const format = query.get("format") === "png" ? "png" : "svg";
  const client = await api(`/o/${org}/b/${brand}/payment-links/${link}`);
  const result = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/payment-links/{link_id}/qr", {
    params: { path: { org_id: org, brand_id: brand, link_id: link }, query: { holds, format } },
    parseAs: "arrayBuffer",
  });
  if (!result.data) return new NextResponse("Not available", { status: result.response.status });
  return new NextResponse(result.data, {
    headers: {
      "Content-Type": TYPES[format],
      "Content-Disposition": `${query.get("download") ? "attachment" : "inline"}; filename="payment-qr-${holds}.${format}"`,
      "Cache-Control": "private, no-store",
      "X-Content-Type-Options": "nosniff",
      // An SVG opened on its own must not run anything.
      "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
    },
  });
}
