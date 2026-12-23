import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { ownFields } from "@/lib/form-fields";

/**
 * A press before the page is ready. Until React has hydrated a form, its `onSubmit` does not
 * exist: the browser sends the form by itself. With no `action` that is a plain GET to the
 * same page: it reloads with the fields in its address and nothing is saved (found 2026-12-22,
 * first as a browser test that failed by chance, then as something a person on a slow phone
 * meets). A form whose `action` is a function is rendered so that the press still works.
 */
const web = fileURLToPath(new URL("..", import.meta.url));

/**
 * Forms that work only through the browser's scripts (they upload a file from the page, or
 * talk to the assistant) and still send that plain GET on an early press. This list may only
 * shrink: a new form names its action, as components/action-form.tsx does.
 */
const NOT_YET = new Set([
  "app/o/[org]/b/[brand]/studio/photo/photo-shoot.tsx",
  "app/o/[org]/b/[brand]/studio/photo/post-from-picture.tsx",
  "components/asset-upload.tsx",
  "components/assistant-chat.tsx",
  "components/create-box.tsx",
  "components/document-upload.tsx",
  "components/inspiration-drop.tsx",
]);

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "node_modules" || name.startsWith(".") ? [] : sources(path);
    return path.endsWith(".tsx") ? [path] : [];
  });
}

/** Each `<form …>` opening tag of a file, up to the `>` that closes it. */
function formTags(source: string): string[] {
  const tags: string[] = [];
  for (let at = source.indexOf("<form"); at !== -1; at = source.indexOf("<form", at + 1)) {
    if (/[A-Za-z0-9]/.test(source[at + 5] ?? "")) continue;
    let depth = 0;
    let end = at;
    for (; end < source.length; end++) {
      const c = source[end];
      if (c === "{") depth++;
      if (c === "}") depth--;
      if (c === ">" && depth === 0 && source[end - 1] !== "=") break;
    }
    tags.push(source.slice(at, end + 1));
  }
  return tags;
}

describe("a press before the page is ready", () => {
  it("every form that submits through onSubmit also names its action", () => {
    const without = [join(web, "app"), join(web, "components")]
      .flatMap(sources)
      .filter((path) => formTags(readFileSync(path, "utf8")).some((tag) => /\bonSubmit=/.test(tag) && !/\baction=/.test(tag)))
      .map((path) => relative(web, path))
      .sort();
    expect(without).toEqual([...NOT_YET].sort());
  });

  it("a form that can only work through its script keeps its submit disabled until the page is ready", () => {
    // The assistant's chat is not there yet; every other form on the list waits for hydration.
    const waiting = [...NOT_YET].filter((path) => path !== "components/assistant-chat.tsx");
    const without = waiting.filter((path) => {
      const source = readFileSync(join(web, path), "utf8");
      return !source.includes('from "@/lib/use-hydrated"') || !/disabled=\{!hydrated\b/.test(source);
    });
    expect(without).toEqual([]);
  });

  it("the page's own submit leaves out React's hidden fields", () => {
    const data = new FormData();
    data.append("$ACTION_REF_3", "");
    data.append("$ACTION_3:0", "{}");
    data.append("note", "Looks right");
    data.append("$ACTION_KEY", "k1");
    data.append("then", "sent");
    expect([...ownFields(data).entries()]).toEqual([
      ["note", "Looks right"],
      ["then", "sent"],
    ]);
  });
});
