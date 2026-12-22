/**
 * Things ticked in a list, kept in the order they were ticked: for pictures, the first one
 * ticked is the first slide of a carousel. A form sends its ticked checkboxes in the order
 * they sit on the page, so a post used to get its pictures in library order whatever order
 * they were picked in.
 */

/**
 * The order after a tick or an untick. `checked` is what is ticked now, in page order. What
 * was already in order keeps its place, what was unticked leaves, and what is newly ticked
 * joins at the end.
 */
export function tickOrder(before: readonly string[], checked: readonly string[]): string[] {
  const now = new Set(checked);
  const kept = before.filter((id) => now.has(id));
  return [...kept, ...checked.filter((id) => !kept.includes(id))];
}

/**
 * Puts a form's values for `name` in tick order, in place. Only values the form is sending
 * are kept, and one it sends that is not in `order` (ticked before the page was ready) stays,
 * after the others.
 */
export function inTickOrder(data: FormData, name: string, order: readonly string[]): void {
  const sent = data.getAll(name).map(String);
  data.delete(name);
  for (const value of tickOrder(order, sent)) data.append(name, value);
}
