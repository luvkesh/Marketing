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

  it("lets every app page show pictures from the business's own website, and no other page", () => {
    const img = (path: string) =>
      (proxy(new NextRequest(`http://localhost:3000${path}`)).headers.get("Content-Security-Policy") ?? "")
        .split("; ")
        .find((d) => d.startsWith("img-src ")) ?? "";
    // Moving from Home to setup keeps Home's document, and so Home's policy.
    expect(img("/o/acme/b/main/home")).toContain(" https:");
    expect(img("/o/acme/b/main/setup")).toContain(" https:");
    expect(img("/o")).toContain(" https:");
    expect(img("/")).not.toContain("https:");
    expect(img("/organic")).not.toContain("https:");
    const csp = proxy(new NextRequest("http://localhost:3000/o/acme/b/main/setup")).headers.get("Content-Security-Policy") ?? "";
    expect(csp).toContain("connect-src 'self'");
    expect(csp).toContain("default-src 'self'");
  });

  it("plays free library previews from their own addresses only on that page", () => {
    const on = (path: string, name: string) =>
      (proxy(new NextRequest(`http://localhost:3000${path}`)).headers.get("Content-Security-Policy") ?? "")
        .split("; ")
        .find((d) => d.startsWith(`${name} `)) ?? "";
    expect(on("/o/1/b/2/assets/stock", "img-src")).toContain(" https:");
    expect(on("/o/1/b/2/assets/stock", "media-src")).toContain(" https:");
    expect(on("/o/1/b/2/assets", "media-src")).not.toContain(" https:");
    expect(on("/o/1/b/2/assets/stock/x", "media-src")).not.toContain(" https:");
    expect(on("/o/1/b/2/assets/stock", "connect-src")).toBe("connect-src 'self'");
  });

  it("asks browsers to stay on HTTPS only where the site is served over HTTPS", () => {
    const hsts = () => proxy(new NextRequest("http://localhost:3000/")).headers.get("Strict-Transport-Security");
    vi.stubEnv("MOS_WEB_URL", "http://localhost:3000");
    expect(hsts()).toBeNull();
    vi.stubEnv("MOS_WEB_URL", "https://app.example.test");
    expect(hsts()).toBe("max-age=31536000");
  });
});
