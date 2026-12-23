/**
 * When a page that waits for something (a website read, a video, an export) asks the server
 * again. One round at a time, slower when the server is slow or failing, so load does not
 * pile up exactly when the API struggles.
 */

/** The longest wait between two rounds. */
export const POLL_MAX_MS = 60_000;

/**
 * The wait before the next round: the page's own pace, or twice as long as the last round
 * took when the server was slower than that, never more than a minute.
 */
export function pollDelay(seconds: number, lastTookMs = 0): number {
  return Math.min(POLL_MAX_MS, Math.max(seconds * 1000, lastTookMs * 2));
}

/** The wait before asking again after `failures` failed rounds in a row (1, 2, 4… times the pace). */
export function retryDelay(seconds: number, failures: number): number {
  return Math.min(POLL_MAX_MS, seconds * 1000 * 2 ** Math.max(0, failures - 1));
}

/**
 * The page that was polling when it failed, kept in this tab's memory: the error screen of
 * that page keeps trying on its own (with back-off) instead of stopping polling for good.
 */
interface PollNote {
  path: string;
  seconds: number;
  at: number;
  failures: number;
}

let note: PollNote | null = null;

/** Called by a polling page each time a round renders (so the failures start again from 0). */
export function notePolling(path: string, seconds: number, now = Date.now()): void {
  note = { path, seconds, at: now, failures: 0 };
}

/**
 * For an error screen on `path`: how long to wait before trying again by itself, or null when
 * the page was not polling (then only the person's Try again retries). Reads only.
 */
export function pollRetryAfter(path: string, now = Date.now()): number | null {
  if (!note || note.path !== path) return null;
  // A poll that last rendered (or failed) long ago is not this error's cause.
  if (now - note.at > POLL_MAX_MS * 2) return null;
  return retryDelay(note.seconds, note.failures + 1);
}

/** Counts one more failed round for the polling page on `path`. */
export function notePollFailure(path: string, now = Date.now()): void {
  if (note?.path === path) note = { ...note, failures: note.failures + 1, at: now };
}
