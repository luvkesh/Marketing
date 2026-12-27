/**
 * Security round (web #1): a form on another site cannot sign anyone out. The answer's
 * cookie deletions would apply even though the browser sends no cookies cross-site.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const jar = new Map<string, string>();
const deleted: string[] = [];

vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (jar.has(name) ? { name, value: jar.get(name) } : undefined),
    getAll: () => [...jar.entries()].map(([name, value]) => ({ name, value })),
    set: (name: string, value: string) => {
      jar.set(name, value);
    },
    delete: (name: string | { name: string }) => {
      const n = typeof name === "string" ? name : name.name;
      deleted.push(n);
      jar.delete(n);
    },
  }),
  headers: async () => new Headers(),
}));

beforeEach(() => {
  jar.clear();
  deleted.length = 0;
  process.env.MOS_SESSION_SECRET = "x".repeat(40);
  process.env.MOS_WEB_URL = "https://app.example";
  process.env.MOS_API_URL = "http://api.invalid";
  delete process.env.MOS_OIDC_ISSUER;
  delete process.env.MOS_SIGN_IN_MODE;
});

async function press(headers: Record<string, string>) {
  const { POST } = await import("@/app/auth/logout/route");
  const { NextRequest } = await import("next/server");
  return POST(
    new NextRequest("https://app.example/auth/logout", { method: "POST", headers }),
  );
}

describe("signing out", () => {
  it("refuses a press from another site and deletes no cookie", async () => {
    const presses: Record<string, string>[] = [
      { origin: "https://evil.example", "sec-fetch-site": "cross-site" },
      { origin: "https://evil.example" },
      { "sec-fetch-site": "same-site" },
    ];
    for (const headers of presses) {
      const response = await press(headers);
      expect(response.status).toBe(403);
      expect(deleted).toEqual([]);
    }
  });

  it("signs out on a press from the app's own pages", async () => {
    const response = await press({
      origin: "https://app.example",
      "sec-fetch-site": "same-origin",
    });
    expect(response.status).toBe(303);
    expect(deleted).toContain("mos_session");
  });
});
