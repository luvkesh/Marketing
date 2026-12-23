import { notFound, redirect } from "next/navigation";

import { approvalTarget } from "@/lib/approval-links";
import { requireSession } from "@/lib/auth";

/**
 * The short link a digest carries to one approval request. It holds no right to decide:
 * it asks for sign-in when there is no session (the sign-in then goes straight to the
 * request's page, see `safeReturnTo`) and otherwise opens the request's page, where the API
 * checks the person as on any page. A page (not a route handler), so a redirect here moves
 * the address bar too, and a cut-off link shows the app's "Page not found".
 */
export default async function ApprovalLink({ params }: { params: Promise<{ org: string; brand: string; approval: string }> }) {
  const { org, brand, approval } = await params;
  const target = approvalTarget(org, brand, approval);
  if (!target) notFound();
  await requireSession(`/a/${org}/${brand}/${approval}`);
  redirect(target);
}
