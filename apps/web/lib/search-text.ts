/**
 * Words typed (or pasted, or put in a link) into a search box, without the control
 * characters the API refuses (a NUL crashed the Contacts and Media library pages, bug t6-4):
 * they are dropped, runs of space become one, and the result is cut to `max` characters.
 */
export function searchText(raw: string | undefined, max: number): string {
  return (raw ?? "").replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim().slice(0, max);
}
