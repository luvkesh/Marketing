"use client";

import { Button, InlineAlert } from "@mos/ui";
import Link from "next/link";
import { useParams } from "next/navigation";

import { DocumentTitle } from "@/components/document-title";
import { ErrorScreen } from "@/components/error-screen";
import { forbiddenRight } from "@/lib/forbidden";
import { rightLabel } from "@/lib/team";

/**
 * A failure inside one brand page keeps the brand's menu (the layout above this boundary), so
 * the person can go elsewhere; the page itself shows what failed and a Try again.
 */
export default function BrandError({ error, retry }: { error: Error & { digest?: string }; retry: () => void }) {
  const { org, brand } = useParams<{ org: string; brand: string }>();
  const home = `/o/${org}/b/${brand}/home`;
  const right = forbiddenRight(error.digest);
  if (right !== null) {
    // The person's role does not open this page: say what it needs and who can change it.
    return (
      <div className="mx-auto w-full max-w-xl">
        <DocumentTitle title="Not in your role" />
        <h1 className="mb-4 text-2xl font-semibold tracking-tight">Your role does not open this page</h1>
        <InlineAlert tone="info" title={right ? `This page needs “${rightLabel(right)}”` : "This page needs a right your role does not have"}>
          <p>
            People who can change rights on Team can add it to your role. Everything your role allows stays in the
            menu.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button asChild variant="secondary" size="sm">
              <Link href={home}>Go to Home</Link>
            </Button>
          </div>
        </InlineAlert>
      </div>
    );
  }
  return (
    <div className="flex justify-center py-10">
      <ErrorScreen error={error} retry={retry} home={`/o/${org}/b/${brand}/home`} />
    </div>
  );
}
