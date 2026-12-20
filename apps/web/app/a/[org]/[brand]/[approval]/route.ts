import { redirect } from "next/navigation";

import { requireSession } from "@/lib/auth";

const ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * The short link a digest carries to one approval request. It holds no right to decide:
 * it asks for sign-in when there is no session (returning here afterwards, which a brand
 * page's own sign-in redirect would not, as that returns to Home) and then opens the
 * request's page, where the API checks the person as on any page.
 */
export async function GET(_request: Request, { params }: { params: Promise<{ org: string; brand: string; approval: string }> }) {
  const { org, brand, approval } = await params;
  if (![org, brand, approval].every((id) => ID.test(id))) return new Response(null, { status: 404 });
  await requireSession(`/a/${org}/${brand}/${approval}`);
  redirect(`/o/${org}/b/${brand}/approvals/${approval}`);
}
