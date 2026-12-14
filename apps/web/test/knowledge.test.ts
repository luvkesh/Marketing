import { describe, expect, it } from "vitest";

import { declaredType, formatBytes, parseFactValue } from "@/lib/knowledge";

describe("declaredType", () => {
  it("prefers an accepted browser type, else the extension", () => {
    expect(declaredType({ name: "a.pdf", type: "application/pdf" })).toBe("application/pdf");
    expect(declaredType({ name: "notes.MD", type: "" })).toBe("text/markdown");
    expect(declaredType({ name: "x.exe", type: "application/x-msdownload" })).toBe("application/x-msdownload");
  });
});

describe("parseFactValue", () => {
  it("keeps JSON types and treats other input as text", () => {
    expect(parseFactValue("2006")).toBe(2006);
    expect(parseFactValue("true")).toBe(true);
    expect(parseFactValue('["a","b"]')).toEqual(["a", "b"]);
    expect(parseFactValue("24x7 support")).toBe("24x7 support");
    expect(parseFactValue("  ")).toBeNull();
  });
});

it("formats sizes", () => {
  expect(formatBytes(512)).toBe("512 B");
  expect(formatBytes(2048)).toBe("2.0 KB");
  expect(formatBytes(5 * 1024 * 1024)).toBe("5.0 MB");
});
