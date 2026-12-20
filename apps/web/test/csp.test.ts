import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { proxy } from "../proxy";

async function directive(name: string): Promise<string> {
  const csp = (await proxy(new NextRequest("http://localhost:3000/"))).headers.get("Content-Security-Policy") ?? "";
  return csp.split("; ").find((d) => d.startsWith(`${name} `)) ?? "";
}

describe("content security policy", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("lets pages show pictures, play videos and upload from object storage", async () => {
    vi.stubEnv("MOS_UPLOAD_ORIGIN", "https://mos-media.s3.ap-south-1.amazonaws.com");
    for (const name of ["img-src", "media-src", "connect-src"]) {
      expect(await directive(name)).toContain("https://mos-media.s3.ap-south-1.amazonaws.com");
    }
  });

  it("ignores a storage origin that is not a bare origin", async () => {
    vi.stubEnv("MOS_UPLOAD_ORIGIN", "https://evil.test; script-src *");
    expect(await directive("img-src")).toBe("img-src 'self' data: blob:");
  });

  it("asks browsers to stay on HTTPS only where the site is served over HTTPS", async () => {
    const hsts = async () => (await proxy(new NextRequest("http://localhost:3000/"))).headers.get("Strict-Transport-Security");
    vi.stubEnv("MOS_WEB_URL", "http://localhost:3000");
    expect(await hsts()).toBeNull();
    vi.stubEnv("MOS_WEB_URL", "https://app.example.test");
    expect(await hsts()).toBe("max-age=31536000");
  });
});
