import type { HTMLAttributes } from "react";

import { cn } from "./cn";

/** A keyboard key, e.g. the ⌘K shortcut. */
export function Kbd({ className, ...props }: HTMLAttributes<HTMLElement>) {
  return (
    <kbd
      data-slot="kbd"
      className={cn(
        "inline-flex h-5 min-w-5 items-center justify-center rounded-sm border border-border bg-surface-muted px-1 font-sans text-[0.6875rem] font-medium text-fg-muted",
        className,
      )}
      {...props}
    />
  );
}
