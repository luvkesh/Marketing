import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { proxy } from "../proxy";

function directive(name: string): string {
  const csp = proxy(new NextRequest("http://localhost:3000/")).headers.get("Content-Security-Policy") ?? "";
  return csp.split("; ").find((d) => d.startsWith(`${name} `)) ?? "";
}

describe("content security policy", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("lets pages show pictures, play videos and upload from object storage", () => {
    vi.stubEnv("MOS_UPLOAD_ORIGIN", "https://mos-media.s3.ap-south-1.amazonaws.com");
    for (const name of ["img-src", "media-src", "connect-src"]) {
      expect(directive(name)).toContain("https://mos-media.s3.ap-south-1.amazonaws.com");
    }
  });

  it("ignores a storage origin that is not a bare origin", () => {
    vi.stubEnv("MOS_UPLOAD_ORIGIN", "https://evil.test; script-src *");
    expect(directive("img-src")).toBe("img-src 'self' data: blob:");
  });

  it("asks browsers to stay on HTTPS only where the site is served over HTTPS", () => {
    const hsts = () => proxy(new NextRequest("http://localhost:3000/")).headers.get("Strict-Transport-Security");
    vi.stubEnv("MOS_WEB_URL", "http://localhost:3000");
    expect(hsts()).toBeNull();
    vi.stubEnv("MOS_WEB_URL", "https://app.example.test");
    expect(hsts()).toBe("max-age=31536000");
  });
});
