import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const read = (path: string) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), "utf8");

describe("fields on the first screens are 16px on touch (r5-01)", () => {
  it("leaves the library's field size alone on the create-business and new-brand forms", () => {
    for (const path of ["../app/o/create-org-form.tsx", "../app/o/[org]/brands/new/page.tsx"]) {
      const source = read(path);
      for (const tag of source.match(/<(Input|Select|Textarea)\b[^>]*>/g) ?? []) {
        expect(tag).not.toMatch(/text-\[1[0-5]px\]/);
      }
    }
  });
});

describe("Home on a 320px phone (r5-07)", () => {
  it("gives the top tiles' grid one shrinkable column, so a long line truncates inside its card", () => {
    expect(read("../app/o/[org]/b/[brand]/home/page.tsx")).toContain(
      '<FadeIn className="grid grid-cols-[minmax(0,1fr)] gap-4 md:grid-cols-3">',
    );
  });
});

describe("the welcome bar on a 320px phone (r5-02)", () => {
  it("lets the wordmark shrink beside the bar's buttons", () => {
    const frame = read("../components/brand-mark.tsx");
    expect(frame).toContain('className="mos-logo max-w-full"');
    expect(frame).toContain('<div className="flex min-w-0 flex-1">');
  });
});

describe("people who can't add goals (r4-03)", () => {
  it("are not pointed at a goal form on Home or Goals", () => {
    const home = read("../app/o/[org]/b/[brand]/home/page.tsx");
    const card = home.slice(home.indexOf('title="No goals yet"'), home.indexOf("</EmptyState>", home.indexOf('title="No goals yet"')));
    expect(card).toMatch(/maySetGoals \?[\s\S]*Add a goal[\s\S]*: \(/);
    expect(home).toContain('can(rights, "objectives.write")');
    expect(home).toMatch(/setup\.left > 0 && !maySetUp/);
    const goals = read("../app/o/[org]/b/[brand]/objectives/page.tsx");
    expect(goals).toMatch(/canWrite\s*\?\s*"Add your first goal with the form/);
  });
});

describe("the Preferences theme card keeps one height (r4 left item)", () => {
  it("shows no hint that appears only for System", () => {
    expect(read("../app/o/[org]/b/[brand]/preferences/page.tsx")).not.toContain("autoHint:");
  });
});
