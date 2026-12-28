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
    expect(await directive("media-src")).toBe("media-src 'self' blob:");
  });

  it("lets every app page show pictures from the business's own website, and no other page", async () => {
    const img = async (path: string) =>
      ((await proxy(new NextRequest(`http://localhost:3000${path}`)))
        .headers.get("Content-Security-Policy") ?? "")
        .split("; ")
        .find((d) => d.startsWith("img-src ")) ?? "";
    // Moving from Home to setup keeps Home's document, and so Home's policy.
    expect(await img("/o/acme/b/main/home")).toContain(" https:");
    expect(await img("/o/acme/b/main/setup")).toContain(" https:");
    expect(await img("/o")).toContain(" https:");
    expect(await img("/")).not.toContain("https:");
    expect(await img("/organic")).not.toContain("https:");
    const csp = (await proxy(new NextRequest("http://localhost:3000/o/acme/b/main/setup"))).headers.get("Content-Security-Policy") ?? "";
    expect(csp).toContain("connect-src 'self'");
    expect(csp).toContain("default-src 'self'");
  });

  it("lets only a wall of love be shown in a frame on another website", async () => {
    const headers = async (path: string) => (await proxy(new NextRequest(`http://localhost:3000${path}`))).headers;
    const ancestors = (h: Headers) => (h.get("Content-Security-Policy") ?? "").split("; ").find((d) => d.startsWith("frame-ancestors ")) ?? "";
    const wall = await headers("/pay/love/abcDEF123_-x");
    expect(ancestors(wall)).toBe("frame-ancestors *");
    expect(wall.get("X-Frame-Options")).toBeNull();
    for (const path of ["/pay/love/abc/x", "/pay/links/abc", "/o/1/b/2/praise-posts", "/"]) {
      const other = await headers(path);
      expect(ancestors(other)).toBe("frame-ancestors 'none'");
      expect(other.get("X-Frame-Options")).toBe("DENY");
    }
  });

  it("plays free library previews from their own addresses only on that page", async () => {
    const on = async (path: string, name: string) =>
      ((await proxy(new NextRequest(`http://localhost:3000${path}`)))
        .headers.get("Content-Security-Policy") ?? "")
        .split("; ")
        .find((d) => d.startsWith(`${name} `)) ?? "";
    expect(await on("/o/1/b/2/assets/stock", "img-src")).toContain(" https:");
    expect(await on("/o/1/b/2/assets/stock", "media-src")).toContain(" https:");
    expect(await on("/o/1/b/2/assets", "media-src")).not.toContain(" https:");
    expect(await on("/o/1/b/2/assets/stock/x", "media-src")).not.toContain(" https:");
    expect(await on("/o/1/b/2/assets/stock", "connect-src")).toBe("connect-src 'self'");
  });

  it("asks browsers to stay on HTTPS only where the site is served over HTTPS", async () => {
    const hsts = async () => (await proxy(new NextRequest("http://localhost:3000/"))).headers.get("Strict-Transport-Security");
    vi.stubEnv("MOS_WEB_URL", "http://localhost:3000");
    expect(await hsts()).toBeNull();
    vi.stubEnv("MOS_WEB_URL", "https://app.example.test");
    expect(await hsts()).toBe("max-age=31536000");
  });
});
