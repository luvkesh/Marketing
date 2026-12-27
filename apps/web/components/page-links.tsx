import Link from "next/link";

import type { PageOf } from "@/lib/paging";

/** "Products 51 to 100 of 2,000." with the pages either side, as on Campaigns and Contacts. */
export function PageLinks({
  pages,
  href,
  label,
  previousLabel = "Previous page",
  nextLabel = "Next page",
}: {
  pages: PageOf;
  href: (page: number) => string;
  /** The nav's name for screen readers, e.g. "More products". */
  label: string;
  previousLabel?: string;
  nextLabel?: string;
}) {
  if (!pages.line && pages.previous === null && pages.next === null) return null;
  return (
    <nav aria-label={label} className="flex flex-wrap items-center gap-4 text-sm" data-testid="page-links">
      {pages.line ? <span className="text-fg-muted">{pages.line}</span> : null}
      {pages.previous !== null ? (
        <Link className="text-accent hover:underline" href={href(pages.previous)}>
          {previousLabel}
        </Link>
      ) : null}
      {pages.next !== null ? (
        <Link className="text-accent hover:underline" href={href(pages.next)}>
          {nextLabel}
        </Link>
      ) : null}
    </nav>
  );
}
