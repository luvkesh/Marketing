/**
 * The choices on a page that are kept in its address after `#` (packages/ui place.ts), so a
 * Refresh opens the page as it was left (owner, 2026-12-29). The library's Tabs, Disclosure,
 * Sheet and Dialog keep their own; this covers the choices a form makes: a radio button
 * (Segmented, OptionTiles, PictureChoice) or a list to pick from (`<select>`), under the field's
 * own name: `#objective=leads&kind=video`.
 *
 * Kept only when the choice is one of a kind on the page (one form has that field), so a list
 * of rows with the same field never puts a choice back in the wrong row, and never for:
 * - typed words, ticks and files (words could be private, and an address is kept in history);
 * - anything inside `data-place="off"` (a sign-in, a confirmation);
 * - a filter form sent by GET: its choices are in the `?query` once sent;
 * - names the library uses itself (`tab`, `open`, `shut`, `sheet`) or values too long for a link.
 */

/** Keys the library writes for itself (packages/ui place.ts). */
export const OWN_KEYS: ReadonlySet<string> = new Set(["tab", "open", "shut", "sheet"]);
/** A value longer than this (a typed-in option, a long id list) stays out of the address. */
export const MAX_VALUE = 80;

/** A radio button or a single-choice list, as the page has it (only what is used here). */
export interface ChoiceField {
  tagName: string;
  type?: string;
  name: string;
  value: string;
  disabled: boolean;
  checked?: boolean;
  multiple?: boolean;
  form: unknown;
  options?: ArrayLike<{ value: string; disabled: boolean }>;
  closest(selector: string): unknown;
  click(): void;
  dispatchEvent(event: Event): boolean;
}

const isRadio = (f: Partial<ChoiceField>) => f.tagName === "INPUT" && f.type === "radio";
const isSelect = (f: Partial<ChoiceField>) => f.tagName === "SELECT" && !f.multiple;

/** Whether a field's choice may be kept in the address. */
export function keepable(field: unknown): field is ChoiceField {
  const f = field as Partial<ChoiceField> | null;
  if (!f || (!isRadio(f) && !isSelect(f))) return false;
  const name = f.name ?? "";
  if (!name || OWN_KEYS.has(name) || name.startsWith("$") || f.disabled) return false;
  if ((f.value ?? "").length > MAX_VALUE) return false;
  if (f.closest?.('[data-place="off"]')) return false;
  // A filter form sent by GET already puts its choices in the ?query, the server's own view.
  if (f.closest?.('form[method="get" i]')) return false;
  return true;
}

/** The fields named `name` on the page, when they all belong to one form (or none): else null. */
export function soleGroup(doc: { getElementsByName(name: string): ArrayLike<unknown> }, name: string): ChoiceField[] | null {
  const fields = Array.from(doc.getElementsByName(name) as ArrayLike<Partial<ChoiceField>>).filter(
    (f): f is ChoiceField => isRadio(f) || isSelect(f),
  );
  if (!fields.length) return null;
  const forms = new Set(fields.map((f) => f.form));
  const kinds = new Set(fields.map((f) => f.tagName));
  return forms.size === 1 && kinds.size === 1 ? fields : null;
}

/**
 * Puts one kept choice back: checks the radio button (by a click, so the page's own handlers
 * hear it, as they would a person's) or picks the option. True when it is chosen now.
 */
export function putChoiceBack(fields: readonly ChoiceField[], value: string): boolean {
  const first = fields[0];
  if (!first) return false;
  if (isSelect(first)) {
    if (first.value === value) return true;
    const options = Array.from(first.options ?? []);
    if (first.disabled || !options.some((o) => o.value === value && !o.disabled)) return false;
    // React tracks a select's value through the change event: set it as a person's pick would.
    first.value = value;
    first.dispatchEvent(new Event("change", { bubbles: true }));
    return first.value === value;
  }
  const radio = fields.find((f) => f.value === value);
  if (!radio || radio.disabled) return false;
  if (!radio.checked) radio.click();
  return radio.checked === true;
}

/** Whether a `#fragment` holds more than a plain anchor (the browser then cannot scroll to it). */
export function hasPlace(hash: string): boolean {
  return hash.includes("=");
}
