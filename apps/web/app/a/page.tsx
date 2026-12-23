import { notFound, redirect } from "next/navigation";

import { approvalListTarget } from "@/lib/approval-links";
import { requireSession } from "@/lib/auth";

/**
 * The link on a WhatsApp digest's button: `/a?to=<org>.<brand>`. A WhatsApp template's
 * button takes one value at the end of its address, so the two ids travel as one. Like the
 * email's links it holds no right to decide: it asks for sign-in when there is no session,
 * and opens the list of what waits, where the API checks the person. A page (not a route
 * handler), so a redirect here moves the address bar too, and a cut-off link shows the
 * app's "Page not found".
 */
export default async function ApprovalListLink({ searchParams }: { searchParams: Promise<{ to?: string | string[] }> }) {
  const { to } = await searchParams;
  const value = typeof to === "string" ? to : "";
  const target = approvalListTarget(value);
  if (!target) notFound();
  await requireSession(`/a?to=${value}`);
  redirect(target);
}
