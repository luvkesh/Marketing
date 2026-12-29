"use client";

import { Tabs as TabsPrimitive } from "radix-ui";
import { type ComponentProps, type ReactNode, useEffect, useRef, useState } from "react";

import { cn } from "./cn";
import { placeValue, writePlace } from "./place";

/**
 * Tabs after shadcn/ui's (MIT, see THIRD_PARTY_NOTICES.md): arrow keys move between them.
 *
 * The chosen tab is kept in the address (`#tab=runs`, lib place.ts), so a Refresh or a shared
 * link opens the same tab. `place` names the key when a page has two sets of tabs; `false`
 * keeps the choice out of the address. Tabs the page controls (`value`) keep their own place.
 */
export function Tabs({
  className,
  place = "tab",
  defaultValue,
  value,
  onValueChange,
  ...props
}: ComponentProps<typeof TabsPrimitive.Root> & { place?: string | false }) {
  const root = useRef<HTMLDivElement>(null);
  const [own, setOwn] = useState(defaultValue);
  const kept = value === undefined && place !== false;
  // The server never sees `#`: the kept tab is chosen once the page is in the browser, and
  // only when it is one of these tabs (an old link may name a tab that is gone).
  useEffect(() => {
    if (!kept) return;
    const want = placeValue(place);
    const has = [...(root.current?.querySelectorAll<HTMLElement>('[data-slot="tabs-trigger"]') ?? [])].some(
      (t) => t.dataset.value === want && !t.hasAttribute("disabled"),
    );
    if (want && has) setOwn(want);
  }, [kept, place]);
  const change = (next: string) => {
    if (kept) {
      setOwn(next);
      writePlace(place, next === defaultValue ? null : next);
    }
    onValueChange?.(next);
  };
  return (
    <TabsPrimitive.Root
      ref={root}
      data-slot="tabs"
      className={cn("flex flex-col gap-4", className)}
      {...(value === undefined ? { value: own } : { value })}
      onValueChange={change}
      {...props}
    />
  );
}

export function TabsList({ className, ...props }: ComponentProps<typeof TabsPrimitive.List>) {
  return (
    <TabsPrimitive.List
      data-slot="tabs-list"
      className={cn(
        // Wraps on a narrow screen so every tab stays in view; 20 px corners read as a pill on one line.
        "mos-track inline-flex w-fit max-w-full flex-wrap items-center gap-1 rounded-[1.25rem] p-1",
        className,
      )}
      {...props}
    />
  );
}

/** `icon` is a small decorative picture shown before the tab's words (in the app: `<Art size={22} />`). */
export function TabsTrigger({
  className,
  icon,
  children,
  ...props
}: ComponentProps<typeof TabsPrimitive.Trigger> & { icon?: ReactNode }) {
  return (
    <TabsPrimitive.Trigger
      data-slot="tabs-trigger"
      data-value={props.value}
      className={cn(
        "inline-flex h-8 items-center justify-center gap-1.5 whitespace-nowrap rounded-full px-3.5 text-sm font-medium text-fg-muted",
        "transition-[color,background-color,box-shadow] duration-150 ease-soft hover:text-fg",
        // The chosen tab's emerald pill is in styles.css ([data-slot="tabs-trigger"][data-state="active"]).
        "disabled:pointer-events-none disabled:opacity-50",
        className,
      )}
      {...props}
    >
      {icon ? (
        <span aria-hidden="true" className="flex size-[22px] items-center justify-center [&>img]:size-full">
          {icon}
        </span>
      ) : null}
      {children}
    </TabsPrimitive.Trigger>
  );
}

export function TabsContent({ className, ...props }: ComponentProps<typeof TabsPrimitive.Content>) {
  return (
    <TabsPrimitive.Content
      data-slot="tabs-content"
      className={cn(
        // A panel is a Tab stop (Radix): it shows the same focus outline as everything else.
        "rounded-2xl focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-focus data-[state=active]:animate-in data-[state=active]:fade-in-0",
        className,
      )}
      {...props}
    />
  );
}
