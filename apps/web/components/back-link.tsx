import Link from "next/link";
import type { ReactNode } from "react";

/**
 * A link back to the page above ("← Goals"). The arrow is drawn, not read: a screen reader
 * says "Goals, link" rather than "left arrow Goals". Each place keeps its own look (className).
 */
export function BackLink({ href, className, children }: { href: string; className?: string; children: ReactNode }) {
  return (
    <Link href={href} className={className}>
      <span aria-hidden="true">←</span> {children}
    </Link>
  );
}
