import type { MetadataRoute } from "next";

import { siteUrl } from "@/lib/site";

export const dynamic = "force-dynamic";

/** Only the public landing page; everything else needs a sign-in. */
export default function sitemap(): MetadataRoute.Sitemap {
  // The same address as the page's canonical link, which Next writes without the slash.
  return [{ url: siteUrl(), changeFrequency: "weekly", priority: 1 }];
}
