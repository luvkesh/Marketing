"use client";

import { useState, type ReactNode } from "react";

import { cn } from "./cn";
import { Tooltip, TooltipContent, TooltipTrigger } from "./tooltip";

/**
 * A plain word with the platform's own term one hover, focus or tap away (plain words
 * first, for business owners as much as marketers). The dotted underline says there is
 * more to read; the tooltip names the term the platform uses and explains it in a line.
 */
export function Term({
  children,
  term,
  explanation,
  className,
}: {
  /** The plain words shown in the text. */
  children: ReactNode;
  /** The platform's own name for it, e.g. "CTR (click-through rate)". */
  term: string;
  /** One sentence in plain words. */
  explanation: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Tooltip open={open} onOpenChange={setOpen}>
      <TooltipTrigger asChild>
        <button
          type="button"
          data-slot="term"
          // A tap opens it on touch screens, where there is no hover; a tap elsewhere,
          // Escape or moving focus away closes it.
          onClick={(event) => {
            event.preventDefault();
            setOpen(true);
          }}
          className={cn(
            "cursor-help rounded-sm text-left underline decoration-fg-muted/70 decoration-dotted underline-offset-4",
            "transition-colors duration-150 hover:decoration-accent",
            // A finger-sized target on touch screens (28px tall, not 20) that moves nothing:
            // the padding is taken back by an equal negative margin.
            "pointer-coarse:-my-1 pointer-coarse:py-1",
            className,
          )}
        >
          {children}
        </button>
      </TooltipTrigger>
      <TooltipContent>
        <span className="block font-medium">{term}</span>
        <span className="mt-0.5 block opacity-85">{explanation}</span>
      </TooltipContent>
    </Tooltip>
  );
}
