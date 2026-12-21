/**
 * The Ask panel (a Radix sheet) and the search palette (a native <dialog>) live in different
 * layer systems, so neither knew the other was open: Escape and clicks went to the panel
 * behind. Only one of them is open at a time: opening one tells the other to close.
 */
export type Overlay = "ask" | "palette";

const EVENT = "mos:overlay-open";

export function announceOpen(which: Overlay): void {
  window.dispatchEvent(new CustomEvent<Overlay>(EVENT, { detail: which }));
}

/** Calls `close` whenever another overlay opens. Returns the unsubscribe function. */
export function closeWhenOtherOpens(mine: Overlay, close: () => void): () => void {
  const listener = (event: Event) => {
    if ((event as CustomEvent<Overlay>).detail !== mine) close();
  };
  window.addEventListener(EVENT, listener);
  return () => window.removeEventListener(EVENT, listener);
}
