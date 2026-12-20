import { describe, expect, it } from "vitest";

import { initial } from "@/lib/names";

describe("initial", () => {
  it("keeps an emoji or an accented letter whole", () => {
    expect(initial("🚀 Café")).toBe("🚀");
    expect(initial("🌶️ Spicy Brand")).toBe("🌶️");
    expect(initial("éclair")).toBe("É");
    expect(initial("e\u0301clair")).toBe("E\u0301");
  });

  it("uses the first letter in capitals, and ? for no name", () => {
    expect(initial("aertrip")).toBe("A");
    expect(initial("  zeta")).toBe("Z");
    expect(initial("   ")).toBe("?");
  });
});
