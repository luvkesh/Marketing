/**
 * The note a page shows after an action whose form leaves the page with it (Archive moves the
 * product to another list, Delete takes the group away), so its own success line is never
 * seen. The action redirects with `?done=<word>`; the page looks the word up in its own list.
 * An unknown word, or none, shows nothing.
 */
export function doneNotice<K extends string>(value: string | string[] | undefined, words: Record<K, string>): string | null {
  const v = Array.isArray(value) ? value[0] : value;
  return v !== undefined && Object.hasOwn(words, v) ? words[v as K] : null;
}
