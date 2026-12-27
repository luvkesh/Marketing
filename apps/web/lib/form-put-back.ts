/**
 * Puts what was typed back into a form after "Confirm it's you" or an app update reloaded
 * the page (`components/action-form.tsx`).
 *
 * Fields a component holds in React state (BrandAccess's "All brands / Only these brands"
 * switch) must be changed the way a person changes them, or the component never hears of
 * it: a tick is a click, and a typed value is set through the element's own setter followed
 * by an `input` (or, for a select, `change`) event. Changing one can show more fields (the
 * brand tiles appear once "Only these brands" is chosen), so the caller runs this again after
 * React has drawn the page, until nothing changes (`putBackAll`).
 */

/** The parts of a form field this needs; real elements have them all. */
export type Restorable = {
  tagName: string;
  name: string;
  type?: string;
  value: string;
  checked?: boolean;
  disabled?: boolean;
  multiple?: boolean;
  options?: ArrayLike<{ value: string; selected: boolean }>;
  click?: () => void;
  dispatchEvent?: (event: Event) => boolean;
};

function setValue(element: Restorable, value: string): void {
  // React tracks the value it last set; going through the prototype's setter makes the
  // following event count as a change (how testing libraries type into controlled fields).
  const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(element) as object, "value")?.set;
  if (setter) setter.call(element, value);
  else element.value = value;
  const kind = element.tagName === "SELECT" ? "change" : "input";
  element.dispatchEvent?.(new Event(kind, { bubbles: true }));
}

/**
 * One pass over the form's own fields (not the hidden ones the server set, nor files).
 * Returns whether anything changed, so the caller knows to look again for fields that a
 * change has just shown.
 */
export function putBack(elements: Iterable<Restorable>, fields: readonly (readonly [string, string])[]): boolean {
  let changed = false;
  for (const element of elements) {
    const tag = element.tagName;
    if (tag !== "INPUT" && tag !== "SELECT" && tag !== "TEXTAREA") continue;
    if (!element.name || element.disabled) continue;
    const type = element.type ?? "";
    if (tag === "INPUT" && (type === "hidden" || type === "file")) continue;
    if (tag === "INPUT" && (type === "checkbox" || type === "radio")) {
      // An unticked box is not sent at all, so missing from what was kept means unticked.
      const want = fields.some(([n, v]) => n === element.name && v === element.value);
      // A radio is unticked by ticking another one of its group.
      if (element.checked !== want && (type === "checkbox" || want)) {
        if (element.click) element.click();
        else element.checked = want;
        changed = true;
      }
      continue;
    }
    if (tag === "SELECT" && element.multiple && element.options) {
      let moved = false;
      for (const option of Array.from(element.options)) {
        const want = fields.some(([n, v]) => n === element.name && v === option.value);
        if (option.selected !== want) {
          option.selected = want;
          moved = true;
        }
      }
      if (moved) {
        element.dispatchEvent?.(new Event("change", { bubbles: true }));
        changed = true;
      }
      continue;
    }
    const value = fields.find(([n]) => n === element.name)?.[1];
    if (value !== undefined && element.value !== value) {
      setValue(element, value);
      changed = true;
    }
  }
  return changed;
}

/**
 * Puts everything back, waiting for the page to draw fields a change shows (a few rounds at
 * most). With `contentOf`, it stops as soon as the form changed between two rounds by
 * something other than itself (the person typing): what they type now is never overwritten.
 */
export async function putBackAll(
  elements: () => Iterable<Restorable>,
  fields: readonly (readonly [string, string])[],
  drawn: () => Promise<void> = () => new Promise((resolve) => setTimeout(resolve, 0)),
  contentOf?: () => string,
): Promise<void> {
  let after: string | undefined;
  for (let round = 0; round < 4; round++) {
    if (contentOf && after !== undefined && contentOf() !== after) return;
    if (!putBack(elements(), fields)) return;
    after = contentOf?.();
    await drawn();
  }
}
