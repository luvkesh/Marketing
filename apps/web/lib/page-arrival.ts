/**
 * When the page a person is on was there with its scripts running (ms since the document
 * started loading), null until then. Forms that come back after a sign-in, a confirmation or
 * an app update count from here (lib/form-recover.ts).
 */
let at: number | null = null;

export function arrivedAt(): number | null {
  return at;
}

/** Where a person signs in or confirms it's them: the page after one of these has just arrived. */
const SIGN_IN = /^\/(auth|sign-in)(\/|$)/;

/**
 * Notes an arrival: the first page of the document, or the page a sign-in screen led to without
 * loading a new document (the developer sign-in does that). Any other move inside the app is
 * not an arrival, so a form kept earlier does not come back by itself long afterwards.
 */
export function arrive(path: string, before: string | null, now: number = performance.now()): void {
  if (before === null || (before !== path && SIGN_IN.test(before))) at = now;
}
