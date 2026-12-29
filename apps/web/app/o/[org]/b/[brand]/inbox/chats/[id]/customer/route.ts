import { NextResponse } from "next/server";

import { api } from "@/lib/api";

/**
 * Everything kept from and to the customer who wrote this message, as a JSON file to
 * download (owners and admins: the API refuses everyone else). Never cached.
 */
export async function GET(
  _request: Request,
  { params }: { params: Promise<{ org: string; brand: string; id: string }> },
) {
  const { org, brand, id } = await params;
  const client = await api(`/o/${org}/b/${brand}/inbox/chats/${id}`);
  const result = await client.GET(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/comments/{comment_id}/customer",
    {
      params: { path: { org_id: org, brand_id: brand, comment_id: id } },
    },
  );
  const status = result.response.status;
  if (status !== 200 || !result.data) {
    const why =
      status === 403
        ? "Only your Super Admin and admins can download a customer's data."
        : status === 409
          ? "This customer's data was erased."
          : "The customer's data could not be downloaded. Try again.";
    return new NextResponse(why, {
      status,
      headers: { "Content-Type": "text/plain; charset=utf-8" },
    });
  }
  return new NextResponse(JSON.stringify(result.data, null, 2), {
    status: 200,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Content-Disposition": `attachment; filename="customer-${id}.json"`,
      "Cache-Control": "no-store",
    },
  });
}
