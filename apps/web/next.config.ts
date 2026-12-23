import path from "node:path";

import type { NextConfig } from "next";

// Security headers are set per request in proxy.ts.
const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  transpilePackages: ["@mos/ui", "@mos/api-client"],
  // Imports (contacts, products, sales) send the CSV file through a server action; the API takes
  // up to 2 MB, which the file field checks before sending (components/csv-file-field.tsx).
  // The limit is well above that so a bigger file still reaches the action, which says it is
  // too big, instead of the framework refusing the body and showing the error page.
  experimental: { serverActions: { bodySizeLimit: "10mb" } },
  // The service worker is always fetched fresh (Next.js PWA guide), so a fix reaches every phone.
  async headers() {
    // Pictures in public/ were revalidated on every visit (max-age=0). Icons rarely change;
    // landing pictures and videos may be replaced under the same name, so they stay fresher.
    const cached = (source: string, seconds: number, stale: number) => ({
      source,
      headers: [{ key: "Cache-Control", value: `public, max-age=${seconds}, stale-while-revalidate=${stale}` }],
    });
    return [
      cached("/art/:path*", 86_400, 604_800),
      cached("/landing/:path*", 3_600, 86_400),
      {
        source: "/sw.js",
        headers: [
          {
            key: "Content-Type",
            value: "application/javascript; charset=utf-8",
          },
          {
            key: "Cache-Control",
            value: "no-cache, no-store, must-revalidate",
          },
        ],
      },
    ];
  },
  // The container image runs the self-contained server (apps/web/Dockerfile sets this).
  ...(process.env.MOS_STANDALONE === "1"
    ? {
        output: "standalone" as const,
        outputFileTracingRoot: path.join(__dirname, "../.."),
      }
    : {}),
};

export default nextConfig;
