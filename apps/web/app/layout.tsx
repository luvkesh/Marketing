import "@fontsource-variable/sora";
import "@fontsource-variable/caveat";
import "@fontsource/instrument-serif";
import "@fontsource/instrument-serif/400-italic.css";
import "./globals.css";

import type { Metadata, Viewport } from "next";
import { headers } from "next/headers";
import type { ReactNode } from "react";

import { PageArrival } from "@/components/page-arrival";
import { PagePlace } from "@/components/page-place";
import { ServiceWorker } from "@/components/service-worker";
import { EARLY_PRESS_SCRIPT } from "@/lib/early-press";
import { documentLang } from "@/lib/i18n";
import { PATH_HEADER } from "@/lib/page-title";
import { themeAttribute, themeColors } from "@/lib/preferences";
import { preferences } from "@/lib/preferences-server";
import { SITE_DESCRIPTION, SITE_KEYWORDS, SITE_NAME, SITE_OPEN_GRAPH, SITE_TITLE, siteUrl } from "@/lib/site";

// Read at request time so one image serves any deploy URL (MOS_WEB_URL).
export function generateMetadata(): Metadata {
  return {
    metadataBase: new URL(siteUrl()),
    title: { default: SITE_TITLE, template: `%s · ${SITE_NAME}` },
    description: SITE_DESCRIPTION,
    applicationName: SITE_NAME,
    keywords: SITE_KEYWORDS,
    category: "Business software",
    // Signed-in pages are private; the landing page (app/page.tsx) opts back in.
    robots: { index: false, follow: false },
    // Title and description come from each page (Next fills them in), never the landing page's.
    openGraph: { ...SITE_OPEN_GRAPH },
    twitter: { card: "summary_large_image" },
    formatDetection: { telephone: false, email: false, address: false },
    appleWebApp: { capable: true, title: "AutoGrow X", statusBarStyle: "default" },
    // Naming `apple` alone hid the SVG icon in app/icon.svg, so pages had no icon link at all.
    icons: { icon: [{ url: "/icon.svg", type: "image/svg+xml" }], apple: "/apple-touch-icon.png" },
  };
}

// The browser bar follows the theme the person chose (the `mos.theme` cookie), not only the device.
export async function generateViewport(): Promise<Viewport> {
  const { theme } = await preferences();
  // On Android the on-screen keyboard shrinks the page instead of covering it, so a field
  // near the bottom (a reply box, a chat) stays in view while typing.
  return { width: "device-width", initialScale: 1, interactiveWidget: "resizes-content", themeColor: themeColors(theme) };
}

// Our own constant script, with nothing from a request or a person in it: nothing to inject.
const EARLY_PRESS = <script dangerouslySetInnerHTML={{ __html: EARLY_PRESS_SCRIPT }} />; // nosemgrep: mos-web-no-raw-html, typescript.react.security.audit.react-dangerouslysetinnerhtml.react-dangerouslysetinnerhtml

export default async function RootLayout({ children }: { children: ReactNode }) {
  // The person's theme and language are rendered on the server, so the first paint is right.
  const { theme, locale } = await preferences();
  // Only a brand's pages have words in the person's language; English pages say they are English.
  const lang = documentLang((await headers()).get(PATH_HEADER) ?? "", locale);
  return (
    <html lang={lang} data-theme={themeAttribute(theme)}>
      <body className="min-h-screen font-sans antialiased">
        {/* Before anything else: presses made before the page is ready (lib/early-press.ts). */}
        {EARLY_PRESS}
        <PageArrival />
        <PagePlace />
        <ServiceWorker />
        {children}
      </body>
    </html>
  );
}
