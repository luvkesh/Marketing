import { Button, EmptyState } from "@mos/ui";
import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";

import { WelcomeFrame } from "@/components/brand-mark";
import { DocumentTitle } from "@/components/document-title";
import { withAccount } from "@/lib/account-links";
import { approvalTarget, linkOpening, linkRecipient } from "@/lib/approval-links";
import { linkAccounts, requireSession } from "@/lib/auth";

export const metadata: Metadata = { title: "A request for your approval", robots: { index: false, follow: false } };

const ASK_TITLE = "This request was sent to another account";

/**
 * The short link a digest carries to one approval request. It holds no right to decide:
 * it asks for sign-in when there is no session (the sign-in then goes straight to the
 * request's page, see `safeReturnTo`) and otherwise opens the request's page, where the API
 * checks the person as on any page. A page (not a route handler), so a redirect here moves
 * the address bar too, and a cut-off link shows the app's "Page not found".
 *
 * A link from a digest made since t4-1 names its recipient (`?for=<user id>`, an id that
 * grants nothing): with several accounts signed in it opens as that person, not as whoever
 * used the business last, and when that person is not signed in here it asks (sign in as
 * them, or open it as the member who is) rather than open it as someone else. A link
 * without `for` opens as it always did.
 */
export default async function ApprovalLink({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string; approval: string }>;
  searchParams: Promise<{ for?: string | string[] }>;
}) {
  const { org, brand, approval } = await params;
  const target = approvalTarget(org, brand, approval);
  if (!target) notFound();
  const recipient = linkRecipient((await searchParams).for);
  const opening = recipient ? linkOpening(await linkAccounts(org.toLowerCase()), recipient, target) : { kind: "usual" as const };
  if (opening.kind === "as") redirect(withAccount(target, opening.slot));
  if (opening.kind === "usual") {
    const self = `/a/${org}/${brand}/${approval}`;
    await requireSession(recipient ? `${self}?for=${recipient}` : self);
    redirect(target);
  }
  return (
    <WelcomeFrame>
      <div data-slot="card" className="mos-liquid welcome-card w-full max-w-md p-4">
        <DocumentTitle title={ASK_TITLE} />
        <EmptyState title={ASK_TITLE}>
          <p>
            The person this approval link was sent to is not signed in on this browser. Sign in with their account to
            approve or reject it{opening.openAs ? `, or open it as ${opening.openAs.email}` : ""}.
          </p>
          <div className="mt-4 flex flex-wrap justify-center gap-2">
            <Button asChild>
              {/* A full load: the sign-in starts in a route handler. */}
              <a href={opening.signIn}>Sign in with another account</a>
            </Button>
            {opening.openAs ? (
              <Button asChild variant="secondary">
                <a href={withAccount(target, opening.openAs.slot)}>Open as {opening.openAs.email}</a>
              </Button>
            ) : null}
          </div>
        </EmptyState>
      </div>
    </WelcomeFrame>
  );
}
