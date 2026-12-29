"use client";

import { XIcon } from "lucide-react";
import { Dialog as SheetPrimitive } from "radix-ui";
import type { ComponentProps } from "react";

import { cn } from "./cn";
import { useOpener } from "./opener";
import { usePlacedOpen } from "./place-open";

/**
 * A side panel on Radix Dialog, after shadcn/ui's Sheet (MIT, see THIRD_PARTY_NOTICES.md):
 * modal, focus kept inside, Escape or the backdrop closes it, and it slides in from its side.
 */
/**
 * `place` keeps the panel open across a Refresh (`#sheet=filters`, lib place.ts). Only for a
 * panel that holds a view or a form, never one that asks to confirm a step.
 */
export function Sheet({ place, ...props }: ComponentProps<typeof SheetPrimitive.Root> & { place?: string }) {
  return <SheetPrimitive.Root {...props} {...usePlacedOpen(place, props)} />;
}
export const SheetTrigger = SheetPrimitive.Trigger;
export const SheetClose = SheetPrimitive.Close;

const SIDES = {
  right:
    "inset-y-0 right-0 h-full w-[min(100vw,28rem)] border-l data-[state=closed]:slide-out-to-right data-[state=open]:slide-in-from-right",
  left: "inset-y-0 left-0 h-full w-[min(calc(100vw-3rem),20rem)] border-r data-[state=closed]:slide-out-to-left data-[state=open]:slide-in-from-left",
  bottom:
    "inset-x-0 bottom-0 max-h-[85dvh] rounded-t-[28px] border-t data-[state=closed]:slide-out-to-bottom data-[state=open]:slide-in-from-bottom",
} as const;

export function SheetContent({
  className,
  children,
  side = "right",
  closeLabel = "Close",
  onOpenAutoFocus,
  onCloseAutoFocus,
  ...props
}: ComponentProps<typeof SheetPrimitive.Content> & {
  side?: keyof typeof SIDES;
  closeLabel?: string;
}) {
  const opener = useOpener();
  return (
    <SheetPrimitive.Portal>
      <SheetPrimitive.Overlay
        data-slot="sheet-overlay"
        className="fixed inset-0 z-50 bg-black/40 backdrop-blur-[2px] data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:animate-in data-[state=open]:fade-in-0"
      />
      <SheetPrimitive.Content
        data-slot="sheet-content"
        className={cn(
          "mos-liquid fixed z-50 flex flex-col gap-4 text-fg",
          "ease-soft data-[state=closed]:animate-out data-[state=closed]:duration-200 data-[state=open]:animate-in data-[state=open]:duration-250",
          SIDES[side],
          className,
        )}
        onOpenAutoFocus={(event) => {
          opener.remember();
          onOpenAutoFocus?.(event);
        }}
        onCloseAutoFocus={(event) => opener.restore(event, onCloseAutoFocus)}
        {...props}
      >
        {/* Only the inside scrolls, so the close button stays put at the top. */}
        <div className="flex min-h-0 flex-1 flex-col gap-[inherit] overflow-y-auto overscroll-contain">{children}</div>
        <SheetPrimitive.Close
          className="absolute top-3.5 right-3.5 inline-flex size-10 items-center justify-center rounded-full text-fg-muted transition-colors duration-150 hover:bg-surface-muted hover:text-fg"
          aria-label={closeLabel}
        >
          <XIcon aria-hidden="true" className="size-4" />
        </SheetPrimitive.Close>
      </SheetPrimitive.Content>
    </SheetPrimitive.Portal>
  );
}

export function SheetHeader({ className, ...props }: ComponentProps<"div">) {
  return <div data-slot="sheet-header" className={cn("flex flex-col gap-1 p-5 pr-12", className)} {...props} />;
}

export function SheetTitle({ className, ...props }: ComponentProps<typeof SheetPrimitive.Title>) {
  return (
    <SheetPrimitive.Title
      data-slot="sheet-title"
      className={cn("text-base font-semibold text-fg", className)}
      {...props}
    />
  );
}

export function SheetDescription({ className, ...props }: ComponentProps<typeof SheetPrimitive.Description>) {
  return (
    <SheetPrimitive.Description
      data-slot="sheet-description"
      className={cn("text-sm text-fg-muted", className)}
      {...props}
    />
  );
}
