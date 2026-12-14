"use client";

import { Button } from "@mos/ui";
import { useRef, type ReactNode } from "react";

/**
 * A right-hand drawer on the native <dialog>: modal, focus kept inside, Escape closes.
 * Its content is rendered on the server and passed in as children.
 */
export function Drawer({ trigger, title, children }: { trigger: string; title: string; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  return (
    <>
      <Button type="button" variant="secondary" onClick={() => ref.current?.showModal()}>
        {trigger}
      </Button>
      <dialog
        ref={ref}
        aria-label={title}
        className="m-0 ml-auto h-dvh max-h-none w-full max-w-2xl overflow-y-auto border-l border-border bg-surface p-0 text-fg backdrop:bg-black/30"
        onClick={(event) => {
          // A click on the backdrop lands on the dialog element itself.
          if (event.target === ref.current) ref.current.close();
        }}
      >
        <div className="flex flex-col gap-6 p-6">
          <div className="flex items-start justify-between gap-4">
            <h2 className="text-lg font-semibold">{title}</h2>
            <Button type="button" variant="secondary" onClick={() => ref.current?.close()}>
              Close
            </Button>
          </div>
          {children}
        </div>
      </dialog>
    </>
  );
}
