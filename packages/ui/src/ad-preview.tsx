import { Globe, ImageOff } from "lucide-react";

import { cn } from "./cn";

/** Meta shows about this much of an ad's text in the feed before "See more". */
const FEED_TEXT = 125;

/**
 * How a paid ad from an approved post may look in a social feed: who it is from, the post's
 * text, its first picture and the site it links to. It is a guide, not the platform's own
 * rendering: the platform crops pictures and lays the ad out for each place it shows it.
 */
export function AdPreview({
  name,
  text,
  image,
  host,
  action,
  className,
}: {
  /** Who the ad is from (the brand's name). */
  name: string;
  text: string;
  /** The picture's address; none shows an empty frame. */
  image?: string | null;
  /** The site the ad links to ("www.example.com"); none shows nothing below the picture. */
  host?: string | null;
  /** The ad's button ("Send WhatsApp message", "Get quote"); none shows no button. */
  action?: string | null;
  className?: string;
}) {
  const words = text.trim();
  const long = words.length > FEED_TEXT;
  const shown = long ? `${words.slice(0, FEED_TEXT).trimEnd()}…` : words;
  return (
    <figure
      data-slot="ad-preview"
      className={cn(
        "w-full max-w-[340px] overflow-hidden rounded-[18px] border border-border/70 bg-surface-raised text-fg shadow-xs",
        className,
      )}
    >
      <div className="flex items-center gap-2.5 px-3.5 pt-3">
        <span
          aria-hidden="true"
          className="grid size-9 shrink-0 place-items-center rounded-full bg-accent/15 text-sm font-semibold text-accent"
        >
          {name.trim().charAt(0).toUpperCase() || "?"}
        </span>
        <span className="flex min-w-0 flex-col leading-tight">
          <span className="truncate text-sm font-semibold">{name}</span>
          <span className="flex items-center gap-1 text-[0.75rem] text-fg-muted">
            Sponsored <Globe aria-hidden="true" className="size-3" />
          </span>
        </span>
      </div>
      <p className="px-3.5 py-2.5 text-[0.875rem] leading-snug break-words whitespace-pre-line" data-testid="ad-preview-text">
        {shown || <span className="text-fg-muted">No text yet</span>}
        {long ? <span className="text-fg-muted"> See more</span> : null}
      </p>
      <div className="relative aspect-square w-full bg-surface-muted">
        {image ? (
          // A plain image: the library is not tied to Next.js, and the address is a short-lived signed link.
          <img src={image} alt="The ad's picture" className="absolute inset-0 size-full object-cover" />
        ) : (
          <span className="absolute inset-0 grid place-items-center text-[0.8125rem] text-fg-muted">
            <span className="flex flex-col items-center gap-1">
              <ImageOff aria-hidden="true" className="size-6" />
              No picture
            </span>
          </span>
        )}
      </div>
      {host || action ? (
        <div className="flex items-center justify-between gap-2 border-t border-border/70 bg-surface-muted/60 px-3.5 py-2">
          {host ? (
            <p className="min-w-0 truncate text-[0.75rem] tracking-wide text-fg-muted uppercase" data-testid="ad-preview-host">
              {host}
            </p>
          ) : (
            <span />
          )}
          {action ? (
            <span className="shrink-0 rounded-[8px] bg-surface px-2.5 py-1 text-[0.75rem] font-semibold text-fg shadow-xs" data-testid="ad-preview-action">
              {action}
            </span>
          ) : null}
        </div>
      ) : null}
    </figure>
  );
}
