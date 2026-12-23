import { notFound } from "next/navigation";

/**
 * An address under a brand that no page answers (`<brand>/nope`, `<brand>/studio/xyz`).
 * Without this, Next shows the bare root not-found page; calling notFound() here shows the
 * brand's own (../not-found.tsx) inside the app frame, with a 404 status. Every real route
 * is more specific than this catch-all, so it never stands in for one.
 */
export default function MissingBrandPage(): never {
  notFound();
}
