import "@fontsource-variable/inter";
import "./globals.css";

import type { Metadata } from "next";
import type { ReactNode } from "react";

import { ServiceWorker } from "@/components/service-worker";
import { themeAttribute } from "@/lib/preferences";
import { preferences } from "@/lib/preferences-server";

export const metadata: Metadata = {
  title: "AI Marketing & Growth OS",
  description: "Multi-tenant AI marketing operating system",
  appleWebApp: {
    capable: true,
    title: "Marketing OS",
    statusBarStyle: "default",
  },
  icons: { apple: "/apple-touch-icon.png" },
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  // The person's theme and language are rendered on the server, so the first paint is right.
  const { theme, locale } = await preferences();
  return (
    <html lang={locale} data-theme={themeAttribute(theme)}>
      <body className="min-h-screen font-sans antialiased">
        <ServiceWorker />
        {children}
      </body>
    </html>
  );
}
