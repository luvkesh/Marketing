import { beforeEach, describe, expect, it, vi } from "vitest";

let answer: { data?: unknown; error?: unknown } = {};
const calls: string[] = [];
vi.mock("next/cache", () => ({ revalidatePath: () => undefined }));
let reads: Record<string, unknown> = {};
vi.mock("@/lib/api", () => ({
  data: (r: { data: unknown }) => r.data,
  api: async () => ({
    GET: async (url: string) => ({ data: reads[url] }),
    POST: async (url: string) => (calls.push(`POST ${url}`), answer),
    PUT: async (url: string) => (calls.push(`PUT ${url}`), answer),
  }),
}));

import { renderToStaticMarkup } from "react-dom/server";

import { addMarket, saveMarket } from "@/app/o/[org]/b/[brand]/languages/actions";
import LanguagesPage from "@/app/o/[org]/b/[brand]/languages/page";

const form = (fields: Record<string, string | string[]>) => {
  const f = new FormData();
  for (const [k, v] of Object.entries(fields)) for (const one of [v].flat()) f.append(k, one);
  return f;
};
const problem = (code: string, title: string) => ({ type: "about:blank", status: 409, code, title, detail: null });

beforeEach(() => {
  answer = {};
  calls.length = 0;
});

describe("markets", () => {
  it("a changed market needs a language too, as a new one does (C13)", async () => {
    const out = await saveMarket("o", "b", "m", {}, form({ country: "IN", region: "UP", currency: "INR", status: "active" }));
    expect(out.error).toBe("Tick at least one language for this market.");
    expect(calls).toEqual([]);
  });

  it("a second market with the same country and name says so plainly (C14)", async () => {
    answer = { error: problem("conflict", "market conflicts with an existing record") };
    const blank = await addMarket("o", "b", {}, form({ country: "US", region: "", currency: "USD", languages: "en-IN" }));
    expect(blank.error).toBe("You already have a market in United States with no name. Give this one a name, such as a state or city.");
    const named = await addMarket("o", "b", {}, form({ country: "IN", region: "Tamil Nadu", currency: "INR", languages: "ta-IN" }));
    expect(named.error).toBe("You already have a market called Tamil Nadu in India. Give this one another name.");
  });

  it("a market in use says the change was refused and what to do (C15)", async () => {
    answer = { error: problem("market_in_use", "versions are written in this market's languages and currency") };
    const out = await saveMarket("o", "b", "m", {}, form({ country: "AE", region: "Dubai", currency: "INR", languages: "en-IN", status: "active" }));
    expect(out.error).toMatch(/cannot change now, because posts are already written for it\. Keep them as they are, or add a new market instead\./);
  });
});

describe("a market with no language (C19)", () => {
  it("asks only people who can change it to tick one", async () => {
    const markets = [{ id: "m", country: "IN", region: "UP", places: [], languages: [], currency: "INR", status: "active" }];
    const page = async (role: string) => {
      reads = {
        "/api/v1/orgs/{org_id}/brands/{brand_id}/languages": { languages: ["en-IN"], main_language: "en-IN", glossary: [], supported: ["en-IN"] },
        "/api/v1/orgs/{org_id}/brands/{brand_id}/markets": markets,
        "/api/v1/me": { memberships: [{ organization_id: "o", role }] },
      };
      return renderToStaticMarkup(await LanguagesPage({ params: Promise.resolve({ org: "o", brand: "b" }) }));
    };
    const viewer = await page("viewer");
    expect(viewer).not.toContain("tick one");
    expect(viewer).toContain("No languages yet, so no posts are written for this market.");
  });
});
