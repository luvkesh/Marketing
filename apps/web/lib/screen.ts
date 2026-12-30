/**
 * What Chief Mo sees of the person's screen (owner, 2026-12-29: "it should be able to see what
 * the user is doing, his current screen, and his usage across the website").
 *
 * With each message the chat sends the outline of the page: its headings, buttons, links, tabs
 * and field labels, each with its visible name and a reference ("s1", "s2"…) written on the
 * element as `data-mos-ref`, so a reply can point at one of them. It never reads what is typed
 * or chosen in a field (no input, textarea, select or option text), nothing inside an element
 * marked `data-private`, and nothing of the chat itself. It also sends the last pages opened in
 * this tab, kept in memory only (gone on reload; never browser storage).
 */

export type ScreenKind = "heading" | "button" | "link" | "tab" | "field" | "section";

export type ScreenItem = { ref: string; kind: ScreenKind; text: string };

export type Seen = { screen: ScreenItem[]; recent: string[] };

/** The API's limits (mos.assistant.api MAX_SCREEN, MAX_RECENT; ScreenItem text 80). */
export const MAX_SCREEN = 80;
export const MAX_RECENT = 5;
export const MAX_ITEM_TEXT = 80;
export const REF = /^s[1-9][0-9]{0,2}$/;
const KINDS: readonly ScreenKind[] = ["heading", "button", "link", "tab", "field", "section"];

const ATTR = "data-mos-ref";
const PICK = "h1, h2, h3, [role='tab'], button, a[href], label, legend, [data-guide]";
// Form controls: their text is what the person typed or chose, never read.
const CONTROL = "input, textarea, select, option, [contenteditable='true']";

/** The text of ``el`` the person can read, without any text inside a form control. */
export function ownText(el: Element): string {
  const parts: string[] = [];
  const walk = (node: Node) => {
    if (node.nodeType === 3) {
      parts.push(node.textContent ?? "");
      return;
    }
    if (node.nodeType !== 1) return;
    const element = node as Element;
    if (element.matches(CONTROL) || element.getAttribute("aria-hidden") === "true") return;
    for (const child of Array.from(element.childNodes)) walk(child);
  };
  walk(el);
  return parts.join(" ").replace(/\s+/g, " ").trim();
}

export function kindOf(el: Element): ScreenKind {
  if (el.hasAttribute("data-guide")) return "section";
  if (/^H[1-3]$/.test(el.tagName)) return "heading";
  if (el.getAttribute("role") === "tab") return "tab";
  if (el.tagName === "A") return "link";
  if (el.tagName === "LABEL" || el.tagName === "LEGEND") return "field";
  return "button";
}

function nameOf(el: Element): string {
  const label = el.getAttribute("data-guide") || el.getAttribute("aria-label") || ownText(el);
  const words = label.replace(/\s+/g, " ").trim();
  return words.length <= MAX_ITEM_TEXT ? words : `${words.slice(0, MAX_ITEM_TEXT - 1).trimEnd()}…`;
}

function shown(el: Element): boolean {
  if (el.closest("[data-private], [aria-hidden='true'], [hidden], [inert]")) return false;
  const box = el.getBoundingClientRect();
  return box.width > 0 && box.height > 0;
}

/**
 * The outline of ``root`` (the page's `main`), first ``MAX_SCREEN`` elements in page order;
 * each gets a fresh reference. Elements with the same kind and name are listed once.
 */
export function readScreen(root: ParentNode | null): ScreenItem[] {
  if (!root) return [];
  for (const old of Array.from(root.querySelectorAll(`[${ATTR}]`))) old.removeAttribute(ATTR);
  const items: ScreenItem[] = [];
  const named = new Set<string>();
  for (const el of Array.from(root.querySelectorAll(PICK))) {
    if (items.length >= MAX_SCREEN) break;
    if (!shown(el)) continue;
    const text = nameOf(el);
    const kind = kindOf(el);
    if (!text || named.has(`${kind}:${text}`)) continue;
    named.add(`${kind}:${text}`);
    const ref = `s${items.length + 1}`;
    el.setAttribute(ATTR, ref);
    items.push({ ref, kind, text });
  }
  return items;
}

/**
 * The element a reply points at: the one with its reference, while it still has that name;
 * after the page changed, the first element of that kind with that name; else null.
 */
export function findPointed(root: ParentNode | null, target: ScreenItem): Element | null {
  if (!root) return null;
  const byRef = root.querySelector(`[${ATTR}="${target.ref}"]`);
  if (byRef && nameOf(byRef) === target.text) return byRef;
  for (const el of Array.from(root.querySelectorAll(PICK))) {
    if (shown(el) && kindOf(el) === target.kind && nameOf(el) === target.text) return el;
  }
  return null;
}

/** Only what the API takes: references, kinds and lengths it accepts (a server action input). */
export function cleanSeen(seen: Seen | null | undefined, page: (path: string) => string | null): Seen {
  const screen = (seen?.screen ?? [])
    .filter((i) => REF.test(i.ref) && KINDS.includes(i.kind) && i.text.trim() && i.text.length <= MAX_ITEM_TEXT)
    .slice(0, MAX_SCREEN)
    .map(({ ref, kind, text }) => ({ ref, kind, text: text.trim() }));
  const recent = [...new Set((seen?.recent ?? []).map(page).filter((p): p is string => p !== null))].slice(0, MAX_RECENT);
  return { screen, recent };
}

// The pages this tab opened under the brand, newest first: memory only, this tab only.
const visited: string[] = [];

/** Notes that the tab opened ``page`` (call on each page change). */
export function notePage(page: string | null) {
  if (!page || visited[0] === page) return;
  visited.unshift(page);
  visited.length = Math.min(visited.length, MAX_RECENT + 1);
}

/** The pages opened before ``page``, newest first. */
export function recentPages(page: string | null): string[] {
  return visited.filter((p, i) => !(i === 0 && p === page)).slice(0, MAX_RECENT);
}
