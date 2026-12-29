"use client";

import { XIcon } from "lucide-react";
import { Dialog as DialogPrimitive } from "radix-ui";
import type { ComponentProps } from "react";

import { cn } from "./cn";
import { useOpener } from "./opener";
import { usePlacedOpen } from "./place-open";

/**
 * A centred pop-up on Radix Dialog: modal, focus kept inside, Escape or the backdrop closes
 * it. Styled by mos-dialog and mos-dialog-backdrop (css/sign-in.css).
 */
/**
 * `place` keeps the pop-up open across a Refresh (`#sheet=connect-instagram`, lib place.ts).
 * Only for one that holds a view or a form, never one that asks to confirm a step.
 */
export function Dialog({ place, ...props }: ComponentProps<typeof DialogPrimitive.Root> & { place?: string }) {
  return <DialogPrimitive.Root {...props} {...usePlacedOpen(place, props)} />;
}
export const DialogTrigger = DialogPrimitive.Trigger;
export const DialogClose = DialogPrimitive.Close;
export const DialogTitle = DialogPrimitive.Title;
export const DialogDescription = DialogPrimitive.Description;

export function DialogContent({
  className,
  children,
  closeLabel = "Close",
  onOpenAutoFocus,
  onCloseAutoFocus,
  ...props
}: ComponentProps<typeof DialogPrimitive.Content> & { closeLabel?: string }) {
  const opener = useOpener();
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className="mos-dialog-backdrop" />
      <DialogPrimitive.Content
        className={cn("mos-dialog", className)}
        onOpenAutoFocus={(event) => {
          opener.remember();
          onOpenAutoFocus?.(event);
          if (event.defaultPrevented) return;
          // On a touch screen focusing the first field brings the keyboard up over the dialog
          // before the person chose to type: focus the dialog itself there.
          if (window.matchMedia("(pointer: coarse)").matches) {
            event.preventDefault();
            (event.currentTarget as HTMLElement | null)?.focus();
          }
        }}
        onCloseAutoFocus={(event) => opener.restore(event, onCloseAutoFocus)}
        {...props}
      >
        <div className="mos-dialog-scroll">{children}</div>
        <DialogPrimitive.Close className="mos-dialog-close" aria-label={closeLabel}>
          <XIcon aria-hidden="true" className="size-4" />
        </DialogPrimitive.Close>
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
}
