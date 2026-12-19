import type { MetadataRoute } from "next";

import { SITE_NAME } from "@/lib/site";

/**
 * The installable web app (growth backlog G.7.1): added to the Home Screen it opens on its
 * own, without the browser's bars. iPhone and iPad are supported from iOS 17 (the owner's
 * minimum); alerts there need the app added to the Home Screen first.
 */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: SITE_NAME,
    short_name: "Super Grow",
    description:
      "Your AI marketing team: approvals, alerts and results on your phone.",
    start_url: "/",
    scope: "/",
    display: "standalone",
    background_color: "#ffffff",
    theme_color: "#4f46e5",
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
      {
        src: "/icon-512.png",
        sizes: "512x512",
        type: "image/png",
        purpose: "maskable",
      },
    ],
  };
}
