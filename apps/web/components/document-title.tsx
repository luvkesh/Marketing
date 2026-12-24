"use client";

import { useEffect } from "react";

import { SITE_NAME } from "@/lib/site";

/**
 * Names the browser tab from inside the page. A not-found or error page shown after the
 * address was already named ("Ads", "Home") would otherwise keep that name in the tab,
 * history and bookmarks: Next.js does not take a not-found page's metadata when a page or
 * layout calls notFound() while rendering.
 */
export function DocumentTitle({ title }: { title: string }) {
  useEffect(() => {
    document.title = `${title} · ${SITE_NAME}`;
  }, [title]);
  return null;
}
