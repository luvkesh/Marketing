import { Card, EmptyState, InlineAlert, buttonVariants } from "@mos/ui";
import type { Metadata } from "next";

import { readLinkPage } from "@/lib/go-link";

export const dynamic = "force-dynamic";

export async function generateMetadata({ params }: { params: Promise<{ token: string }> }): Promise<Metadata> {
  const { token } = await params;
  const found = await readLinkPage(token);
  return { title: found ? `${found.brand}: links` : "Links", robots: { index: false, follow: false } };
}

/**
 * A brand's link page (backlog P.1.5): the one address for an Instagram bio, with a button
 * for each link the business chose. Every button is a tracked link, so each click is counted.
 * Visitors have no account here and the page asks for nothing.
 */
export default async function LinkPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const found = await readLinkPage(token);
  return (
    <main className="mx-auto my-12 max-w-md px-4">
      <Card className="flex flex-col gap-4">
        <h1 className="text-center text-lg font-semibold">{found ? found.brand : "Links"}</h1>
        {!found ? (
          <InlineAlert tone="danger" title="This page does not work">
            Check the address or ask the business for a new one.
          </InlineAlert>
        ) : found.links.length === 0 ? (
          <EmptyState title="Nothing here yet">{found.brand} has not added any links.</EmptyState>
        ) : (
          <ul className="flex flex-col gap-3" data-testid="link-page-links">
            {found.links.map((link) => (
              <li key={link.go_url} className="flex flex-col">
                <a className={buttonVariants({ variant: "secondary" })} href={link.go_url} rel="nofollow noopener">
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
