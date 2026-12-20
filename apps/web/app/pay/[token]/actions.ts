"use server";

import { countPayPageOpen } from "@/lib/pay-page";

/** Called by the page's own script, so link previews and scanners are not counted. */
export async function pageOpened(token: string): Promise<void> {
  await countPayPageOpen(token);
}
