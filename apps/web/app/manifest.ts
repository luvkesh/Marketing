import type { MetadataRoute } from "next";

import { THEME_COLOR } from "@/lib/preferences";
import { SITE_NAME } from "@/lib/site";

/**
 * The installable web app (growth backlog G.7.1): added to the Home Screen it opens on its
 * own, without the browser's bars. iPhone and iPad are supported from iOS 17 (the owner's
 * minimum); alerts there need the app added to the Home Screen first.
 */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: SITE_NAME,
    short_name: "AutoGrow X",
    description:
      "Your AI marketing team: approvals, alerts and results on your phone.",
    start_url: "/",
    scope: "/",
    display: "standalone",
    // The same colours as the page's own theme-color (lib/preferences.ts), so an installed
    // app's title bar does not start green and turn white once the page loads (t1-16).
    background_color: THEME_COLOR.light,
    theme_color: THEME_COLOR.light,
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
      {
        // Full-bleed, with the X kept inside the middle 80% that every mask shape leaves visible.
        src: "/icon-maskable-512.png",
        sizes: "512x512",
        type: "image/png",
        purpose: "maskable",
      },
    ],
  };
}
