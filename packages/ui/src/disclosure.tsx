"use client";

import { ChevronRight } from "lucide-react";
import { Collapsible } from "radix-ui";
import { useState, type ReactNode } from "react";

import { cn } from "./cn";

/**
 * Progressive disclosure: the key facts stay on the page and the rest waits behind one
 * click. The panel's height animates open and closed (tw-animate-css collapsible
 * keyframes on Radix Collapsible's measured height); reduced motion turns that off.
 */
export function Disclosure({
  label = "Show details",
  openLabel = "Hide details",
  defaultOpen = false,
  className,
  children,
}: {
  label?: string;
  openLabel?: string;
  defaultOpen?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <Collapsible.Root open={open} onOpenChange={setOpen} className={className} data-slot="disclosure">
      <Collapsible.Trigger
        className={cn(
          "group inline-flex items-center gap-1 rounded-sm text-sm font-medium text-accent",
          "transition-colors duration-150 hover:text-accent-strong",
        )}
      >
        <ChevronRight
          aria-hidden="true"
          className="size-4 transition-transform duration-200 ease-soft group-data-[state=open]:rotate-90"
        />
        {open ? openLabel : label}
      </Collapsible.Trigger>
      <Collapsible.Content className="overflow-hidden data-[state=closed]:animate-collapsible-up data-[state=open]:animate-collapsible-down">
        <div className="pt-3">{children}</div>
      </Collapsible.Content>
    </Collapsible.Root>
  );
}
