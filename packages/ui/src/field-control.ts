/** The look every text-like field shares (Input, Textarea, Select). Its own file, so the
 * Textarea part can use it without importing form.tsx, which re-exports it. */
export const control = [
  "w-full rounded-xl border border-border/80 bg-field px-3.5 text-[1rem] text-fg sm:pointer-fine:text-[0.875rem] placeholder:text-fg-muted/70",
  "transition-[border-color,box-shadow] duration-150 ease-soft",
  "hover:border-fg-muted/40 focus-visible:border-focus focus-visible:outline-hidden focus-visible:ring-[3px] focus-visible:ring-focus/25",
  "disabled:cursor-not-allowed disabled:opacity-60",
  "aria-[invalid=true]:border-danger aria-[invalid=true]:ring-danger/20",
].join(" ");
