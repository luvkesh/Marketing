import { Button, EmptyState } from "@mos/ui";
import type { Metadata } from "next";
import { headers } from "next/headers";
import Link from "next/link";

import { AccessCheck } from "@/components/access-check";
import { WelcomeFrame } from "@/components/brand-mark";
import { DocumentTitle } from "@/components/document-title";
import { accessHelp, readSession } from "@/lib/auth";
import { PATH_HEADER, URL_HEADER } from "@/lib/page-title";

export const metadata: Metadata = { title: "Page not found" };

export default async function NotFound() {
  // A visitor who is not signed in goes back to the public home page, not to a sign-in.
  const signedIn = Boolean(await readSession().catch(() => null));
  const h = await headers();
  // A business's page: maybe another account signed in here is its member now, or the
  // person's brand was taken away (components/access-check.tsx).
  const help = signedIn ? await accessHelp(h.get(URL_HEADER) ?? h.get(PATH_HEADER) ?? "").catch(() => null) : null;
  const page = (
    <>
      {/* The tab would otherwise keep the name of the page asked for ("Home", "Ads"). */}
      <DocumentTitle title="Page not found" />
      <EmptyState title="Page not found">
        <p>This page does not exist, or you do not have access to it.</p>
        <Button asChild variant="secondary" className="mt-4">
          {signedIn ? <Link href="/o">Back to your organizations</Link> : <Link href="/">Back to the home page</Link>}
        </Button>
      </EmptyState>
    </>
  );
  return (
    <WelcomeFrame>
      <div data-slot="card" className="mos-liquid welcome-card w-full max-w-md p-4">
        {signedIn ? (
          <AccessCheck
            initial={help}
            frame="page"
            labels={{
              switchTitle: "Opening it as {email}",
              switchBody: "The account used here is no longer a member of this business. {email}, also signed in here, is.",
              switchOpen: "Open as {email}",
              lostTitle: "You no longer have access to this brand",
              lostBody: "Your access was changed, or the brand was removed. Open the business to go on with a brand you can use.",
              openBusiness: "Open the business",
            }}
          >
            {page}
          </AccessCheck>
        ) : (
          page
        )}
      </div>
    </WelcomeFrame>
  );
}
