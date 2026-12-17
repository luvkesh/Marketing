import type { HTMLAttributes } from "react";

import { cn } from "./cn";

/** A placeholder block while content loads. Hidden from assistive tech: say "Loading…" nearby. */
export function Skeleton({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      aria-hidden="true"
      data-slot="skeleton"
      className={cn("animate-pulse rounded-md bg-fg/8", className)}
      {...props}
    />
  );
}
