import { Card, EmptyState, buttonVariants } from "@mos/ui";
import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { readLinkPage } from "@/lib/go-link";
import { linkPageMetadata } from "@/lib/tracked-links";

export const dynamic = "force-dynamic";

export async function generateMetadata({ params }: { params: Promise<{ token: string }> }): Promise<Metadata> {
  const { token } = await params;
  const found = await readLinkPage(token);
  return linkPageMetadata(found);
}

/**
 * A brand's link page (backlog P.1.5): the one address for an Instagram bio, with a button
 * for each link the business chose. Every button is a tracked link, so each click is counted.
 * Visitors have no account here and the page asks for nothing.
 */
export default async function LinkPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const found = await readLinkPage(token);
  // A page we do not know: the not-found card (app/pay/not-found.tsx) with a 404 status.
  if (!found) notFound();
  return (
    <main className="mx-auto max-w-md px-4 py-12">
      <Card className="flex flex-col gap-4">
        <h1 className="text-center text-lg font-semibold">{found.brand}</h1>
        {found.links.length === 0 ? (
          <EmptyState title="Nothing here yet">{found.brand} has not added any links.</EmptyState>
        ) : (
          <ul className="flex flex-col gap-3" data-testid="link-page-links">
            {found.links.map((link) => (
              <li key={link.go_url} className="flex flex-col">
                <a className={buttonVariants({ variant: "secondary", wrap: true })} href={link.go_url} rel="nofollow noopener">
                  {link.name}
                </a>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </main>
  );
}
