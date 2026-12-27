import { describe, expect, it } from "vitest";

import { siteAddress } from "@/lib/site-address";

describe("site address", () => {
  it("shows a Hindi domain in its own letters", () => {
    expect(siteAddress("https://xn--81b2aof8f.xn--h2brj9c")).toBe("https://जयपुर.भारत");
    expect(siteAddress("https://xn--81b2aof8f.xn--h2brj9c/about")).toBe("https://जयपुर.भारत/about");
  });

  it("leaves other addresses as they are", () => {
    expect(siteAddress("https://www.example.com")).toBe("https://www.example.com");
    expect(siteAddress("not a url")).toBe("not a url");
  });
});
