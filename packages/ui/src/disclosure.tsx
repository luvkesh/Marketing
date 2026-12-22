"use client";

import { ChevronRight } from "lucide-react";
import { Collapsible } from "radix-ui";
import { useId, useState, type ReactNode } from "react";

import { cn } from "./cn";

const TRIGGER = cn(
  // text-left: a label that wraps in a narrow column stays left-aligned beside its chevron.
  "group inline-flex items-center gap-1 rounded-sm text-left text-sm font-medium text-accent",
  // A finger needs more than the 20px line: on touch screens the toggle is taller (its
  // padding is given back by the margin, so nothing around it moves). A narrow screen gets a
  // finger-sized target too; on a desktop it stays a line of text.
  "pointer-coarse:-my-2.5 pointer-coarse:py-2.5 max-sm:min-h-11",
  "transition-colors duration-150 hover:text-accent-strong",
);

function Chevron() {
  return (
    <ChevronRight
      aria-hidden="true"
      className="size-4 shrink-0 transition-transform duration-200 ease-soft group-data-[state=open]:rotate-90"
    />
  );
}

/**
 * Progressive disclosure: the key facts stay on the page and the rest waits behind one
 * click. The panel's height animates open and closed (tw-animate-css collapsible
 * keyframes on Radix Collapsible's measured height); reduced motion turns that off.
 * It clips with `overflow-clip`, not `overflow-hidden`: a hidden panel can still be scrolled by
 * the browser (Tab into a field, or anything that brings a button into view), and one scrolled
 * while part open slides its content back as it grows, away from under a press.
 *
 * `keepMounted` keeps a closed panel in the page, hidden, so form fields inside it still
 * submit and keep what was typed (Radix Collapsible drops closed content). That panel
 * fades in when it opens instead of growing.
 */
export function Disclosure({
  label = "Show details",
  openLabel = "Hide details",
  defaultOpen = false,
  keepMounted = false,
  className,
  children,
}: {
  label?: string;
  openLabel?: string;
  defaultOpen?: boolean;
  /** Keep the closed panel's content in the page (hidden), e.g. form fields that must submit. */
  keepMounted?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const panel = useId();
  if (keepMounted) {
    const state = open ? "open" : "closed";
    return (
      <div className={className} data-slot="disclosure" data-state={state}>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={panel}
          data-state={state}
          onClick={() => setOpen((o) => !o)}
          className={TRIGGER}
        >
          <Chevron />
          {open ? openLabel : label}
        </button>
        <div
          id={panel}
          hidden={!open}
          data-state={state}
          className="data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:duration-200"
        >
          <div className="pt-3">{children}</div>
        </div>
      </div>
    );
  }
  return (
    <Collapsible.Root open={open} onOpenChange={setOpen} className={className} data-slot="disclosure">
      <Collapsible.Trigger className={TRIGGER}>
        <Chevron />
        {open ? openLabel : label}
      </Collapsible.Trigger>
      <Collapsible.Content className="flow-root overflow-clip data-[state=closed]:animate-collapsible-up data-[state=open]:animate-collapsible-down">
        <div className="pt-3">{children}</div>
      </Collapsible.Content>
    </Collapsible.Root>
  );
}
