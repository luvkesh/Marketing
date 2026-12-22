"use server";

/**
 * The server side of a form that works only through the page's scripts (it sends a file from
 * the page). The form names this as its `action`, so a press the browser sends by itself,
 * before the page is ready, is posted here instead of reloading the page with the fields in
 * its address. Nothing is saved: the file never left the person's device. The form's button
 * waits for the page in the first place, so this is only the last line.
 */
export async function pressedEarly(_previous: string | null, _form: FormData): Promise<string | null> {
  return "The page was still loading, so nothing was sent. Press the button again; if you chose a file, choose it again first.";
}
