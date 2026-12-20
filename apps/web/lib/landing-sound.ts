/**
 * Two things on the landing page can talk: the product video's commentary and the audio
 * tour. Only one may be heard at a time, so whichever starts to make sound says so here and
 * the other goes quiet. It is a plain window event, so neither component needs the other.
 */
export type LandingSound = "video" | "tour";

const EVENT = "sg:sound";

/** Call just before `source` starts to make sound. */
export function announceSound(source: LandingSound): void {
  window.dispatchEvent(new CustomEvent<LandingSound>(EVENT, { detail: source }));
}

/** Calls `quiet` whenever something other than `me` starts to make sound. Returns the undo. */
export function onOtherSound(me: LandingSound, quiet: () => void): () => void {
  const heard = (event: Event) => {
    if (event instanceof CustomEvent && event.detail !== me) quiet();
  };
  window.addEventListener(EVENT, heard);
  return () => window.removeEventListener(EVENT, heard);
}
