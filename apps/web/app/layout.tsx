import "@fontsource-variable/inter";
import "./globals.css";

import type { Metadata } from "next";
import type { ReactNode } from "react";

import { ServiceWorker } from "@/components/service-worker";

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

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen font-sans antialiased">
        <ServiceWorker />
        {children}
      </body>
    </html>
  );
}
