import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve } from "node:path";

import { describe, expect, it } from "vitest";

/**
 * Safari draws an empty date or time field as today's date (or 12:30 PM), which reads as a
 * day someone chose (t5-02). The library's `Input` marks the empty state for these types
 * (`DateInput`, packages/ui/src/date-input.tsx) so the library CSS can hide it; a raw
 * `<input type="date">` in a page skips that. Pages and components use `Input` (or
 * `DateInput`) from @mos/ui for dates and times.
 */
const WEB = resolve(__dirname, "..");
const ROOTS = ["app", "components"].map((d) => join(WEB, d));
const RAW_DATE = /<input\b[^>]*?\btype="(date|datetime-local|time)"/g;

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return files(path);
    return path.endsWith(".tsx") ? [path] : [];
  });
}

describe("date and time fields", () => {
  it("are the library's, never a raw <input type=date|time>", () => {
    const found = ROOTS.flatMap(files).flatMap((path) =>
      [...readFileSync(path, "utf8").matchAll(RAW_DATE)].map((m) => `${relative(WEB, path)}: type="${m[1]}"`),
    );
    expect(found).toEqual([]);
  });
});
