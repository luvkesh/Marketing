import path from "node:path";

import type { NextConfig } from "next";

// Security headers are set per request in proxy.ts.
const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  transpilePackages: ["@mos/ui", "@mos/api-client"],
  // The container image runs the self-contained server (apps/web/Dockerfile sets this).
  ...(process.env.MOS_STANDALONE === "1"
    ? { output: "standalone" as const, outputFileTracingRoot: path.join(__dirname, "../..") }
    : {}),
};

export default nextConfig;
