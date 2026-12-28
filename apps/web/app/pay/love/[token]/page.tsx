import { EmptyState } from "@mos/ui";
import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { PraiseCard } from "@/components/praise-card";
import { readPraiseWall } from "@/lib/go-link";
import { monthOf } from "@/lib/praise";

export const dynamic = "force-dynamic";

export async function generateMetadata({ params }: { params: Promise<{ token: string }> }): Promise<Metadata> {
  const { token } = await params;
  const found = await readPraiseWall(token);
  const title = found ? `What customers say about ${found.brand}` : "Wall of love";
  return {
    title: { absolute: title },
    description: found ? `${found.quotes.length} customers on ${found.brand}, in their own words.` : "This wall does not work.",
    applicationName: null,
    robots: { index: false, follow: false },
    openGraph: { type: "website", title, images: [] },
    twitter: { card: "summary", title, images: [] },
  };
}

/**
 * A brand's wall of love (backlog RM.2): the quotes its customers allowed, from real reviews,
 * in their own words. Visitors have no account; the business may show it in a frame on its
 * own website (the one page that may be framed).
 */
export default async function PraiseWallPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const found = await readPraiseWall(token);
  if (!found) notFound();
  return (
    <main className="mx-auto max-w-5xl px-4 py-10">
      <h1 className="mb-1 text-center text-2xl font-semibold tracking-tight">What customers say about {found.brand}</h1>
      <p className="mb-8 text-center text-[0.8125rem] text-fg-muted">Shared with each customer&apos;s permission, in their own words.</p>
      {found.quotes.length === 0 ? (
        <EmptyState title="Nothing here yet">{found.brand} has not shared any reviews yet.</EmptyState>
      ) : (
        <div className="mos-praise-wall" data-testid="praise-wall">
          {found.quotes.map((q, i) => (
            <PraiseCard
              key={`${q.reviewed_at}-${i}`}
              big={i === 0}
              look={q.style}
              words={q.excerpt}
              name={q.shown_name}
              rating={q.rating}
              where={q.channel_name}
              when={monthOf(q.reviewed_at)}
            />
          ))}
        </div>
      )}
    </main>
  );
}
