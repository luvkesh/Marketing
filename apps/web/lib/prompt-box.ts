/** What a text box's words are for, as the prompt writer reads them (prompt.request@1). */
export type PromptPurpose = "picture" | "video" | "post" | "general";

/** Where a Refine stands, as the text box shows it. */
export type Refined =
  | { state: "working"; id: string }
  | { state: "done"; prompt: string; said: string }
  | { state: "failed"; error: string };

/** How long the text box waits between looks while the prompt writer works, and how long in all. */
/** The most characters the prompt writer reads, and writes back. */
export const MAX_REFINE = 4000;

export const REFINE_POLL_MS = 1500;
export const REFINE_GIVE_UP_MS = 90_000;

/** The links in a text: the prompt writer is told about them (as text; nothing is opened). */
export function linksIn(text: string): string[] {
  const found = (text.match(/https?:\/\/[^\s)\]>"']+/gi) ?? []).map((l) => l.replace(/[.,;:!?]+$/, ""));
  return [...new Set(found)].slice(0, 10);
}

/** Refine needs a few words to work with. */
export function refinable(text: string): boolean {
  return text.trim().split(/\s+/).filter(Boolean).length >= 2;
}
