import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { Button, Field, Input } from "@mos/ui";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

const read = (path: string) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), "utf8");

describe("accessibility of shared parts (round-three hunt)", () => {
  it("a field's hint is read with the field", () => {
    const html = renderToStaticMarkup(
      <Field id="to" label="To" hint="At least a day after From.">
        <Input id="to" name="to" />
      </Field>,
    );
    expect(html).toContain('aria-describedby="to-hint"');
    expect(html).not.toContain("aria-invalid");
  });

  it("a field's error is read with the field and marks it invalid", () => {
    const html = renderToStaticMarkup(
      <Field id="to" label="To" hint="At least a day after From." error="Must come after From.">
        <Input id="to" name="to" aria-describedby="extra" />
      </Field>,
    );
    expect(html).toContain('aria-describedby="extra to-error"');
    expect(html).toContain('aria-invalid="true"');
  });

  it("buttons draw focus as an outline (forced colours keep it; a filled button's shadow can't erase it)", () => {
    const html = renderToStaticMarkup(<Button>Save</Button>);
    expect(html).toContain("focus-visible:outline-2");
    expect(html).not.toContain("focus-visible:outline-none");
  });

  it("a saving form keeps its button focusable (aria-disabled, not disabled)", () => {
    const form = read("../components/action-form.tsx");
    expect(form).not.toMatch(/\bdisabled=\{pending\}/);
    expect(form).toMatch(/aria-disabled=\{pending \|\| undefined\}/);
  });

  it("smooth scrolling in the app follows the reduced-motion setting", () => {
    for (const path of ["../components/action-form.tsx", "../components/draft-notes.tsx", "../app/o/[org]/b/[brand]/calendar/chip.tsx"]) {
      expect(read(path), path).not.toContain('behavior: "smooth"');
    }
  });

  it("dialogs and sheets give focus back to what opened them", () => {
    for (const path of ["../../../packages/ui/src/dialog.tsx", "../../../packages/ui/src/sheet.tsx"]) {
      expect(read(path), path).toContain("opener.restore(");
    }
  });
});
