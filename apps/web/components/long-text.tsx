"use client";

import { ChevronRight } from "lucide-react";
import { useId, useState } from "react";

import { splitLong } from "@/lib/inbox";

/**
 * A customer's long message: its first lines and "…" with "Read the rest"; once open, the
 * whole text as one block and "Hide the rest" after it, so no control cuts a sentence in two.
 */
export function LongText({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const { head, rest } = splitLong(text);
  return (
    <div className="flex flex-col items-start gap-1">
      <p id={id} className="whitespace-pre-wrap wrap-anywhere">
        {rest && !open ? `${head}…` : text}
      </p>
      {rest ? (
        <button
          type="button"
          aria-expanded={open}
          aria-controls={id}
          data-state={open ? "open" : "closed"}
          onClick={() => setOpen((o) => !o)}
          className="group inline-flex items-center gap-1 rounded-sm text-sm font-medium text-accent transition-colors duration-150 hover:text-accent-strong"
        >
          <ChevronRight
            aria-hidden="true"
            className="size-4 transition-transform duration-200 ease-soft group-data-[state=open]:rotate-90"
          />
          {open ? "Hide the rest" : "Read the rest"}
        </button>
      ) : null}
    </div>
  );
}
