"use client";

import { Tabs as TabsPrimitive } from "radix-ui";
import type { ComponentProps, ReactNode } from "react";

import { cn } from "./cn";

/** Tabs after shadcn/ui's (MIT, see THIRD_PARTY_NOTICES.md): arrow keys move between them. */
export function Tabs({ className, ...props }: ComponentProps<typeof TabsPrimitive.Root>) {
  return <TabsPrimitive.Root data-slot="tabs" className={cn("flex flex-col gap-4", className)} {...props} />;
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
      className={cn(
        "inline-flex h-8 items-center justify-center gap-1.5 whitespace-nowrap rounded-full px-3.5 text-sm font-medium text-fg-muted",
        "transition-[color,background-color,box-shadow] duration-150 ease-soft hover:text-fg",
        // The chosen tab's edge (3:1 against the track) is in styles.css, shared with Segmented.
        "data-[state=active]:bg-surface-raised data-[state=active]:text-fg",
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
