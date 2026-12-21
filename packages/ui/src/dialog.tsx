"use client";

import { XIcon } from "lucide-react";
import { Dialog as DialogPrimitive } from "radix-ui";
import type { ComponentProps } from "react";

import { cn } from "./cn";

/**
 * A centred pop-up on Radix Dialog: modal, focus kept inside, Escape or the backdrop closes
 * it. Styled by mos-dialog and mos-dialog-backdrop (css/sign-in.css).
 */
export const Dialog = DialogPrimitive.Root;
export const DialogTrigger = DialogPrimitive.Trigger;
export const DialogClose = DialogPrimitive.Close;
export const DialogTitle = DialogPrimitive.Title;
export const DialogDescription = DialogPrimitive.Description;

export function DialogContent({
  className,
  children,
  closeLabel = "Close",
  ...props
}: ComponentProps<typeof DialogPrimitive.Content> & { closeLabel?: string }) {
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className="mos-dialog-backdrop" />
      <DialogPrimitive.Content className={cn("mos-dialog", className)} {...props}>
        {children}
        <DialogPrimitive.Close className="mos-dialog-close" aria-label={closeLabel}>
          <XIcon aria-hidden="true" className="size-4" />
        </DialogPrimitive.Close>
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
}
