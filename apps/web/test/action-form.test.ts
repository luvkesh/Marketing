import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

/**
 * A form's result is shown where the person pressed: after its fields, just above its button.
 * Above the fields it was off screen on a long form (the contact list's "Apply", found
 * 2026-12-22), and the button seemed to do nothing.
 */
const source = readFileSync(fileURLToPath(new URL("../components/action-form.tsx", import.meta.url)), "utf8");

describe("a form's result", () => {
  it("comes after the form's fields and before its button", () => {
    const fields = source.indexOf("{children}");
    const error = source.indexOf('<InlineAlert tone="danger"');
    const ok = source.indexOf('<InlineAlert tone="success"');
    const button = source.lastIndexOf('<Button type="submit"');
    expect(fields).toBeGreaterThan(0);
    expect(error).toBeGreaterThan(fields);
    expect(ok).toBeGreaterThan(fields);
    expect(button).toBeGreaterThan(Math.max(error, ok));
  });
});
