"use client";

import { Button, Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@mos/ui";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import { FORM_SAVED_EVENT, ownFields } from "@/lib/form-fields";

/**
 * What the page's forms held when it opened. A step of the guided setup keeps nothing until
 * its button is pressed, so Back, Skip and leaving the page check this first (owner rule: no
 * browser storage, so typed answers are not kept elsewhere).
 */
const opened = new WeakMap<HTMLFormElement, string>();

function formsOnPage(): HTMLFormElement[] {
  return [...document.querySelectorAll<HTMLFormElement>("form[data-action-form]")];
}

function contentOf(form: HTMLFormElement): string {
  return JSON.stringify([...ownFields(new FormData(form)).entries()].map(([n, v]) => [n, typeof v === "string" ? v : v.name]));
}

/** Whether anything typed or ticked on the page differs from when it opened. */
export function unsavedChanges(): boolean {
  return formsOnPage().some((form) => {
    const before = opened.get(form);
    return before !== undefined && before !== contentOf(form);
  });
}

/**
 * Notes what the page's forms hold now, and asks before the page is closed or reloaded with
 * changes not saved. Give it a `key` that changes with the step, so each step is noted again.
 */
export function UnsavedGuard() {
  useEffect(() => {
    for (const form of formsOnPage()) opened.set(form, contentOf(form));
    // A form that saved went back to its own fields, or the page moved on: note it again.
    const noteAgain = (event: Event) => {
      const form = event.target instanceof HTMLFormElement ? event.target : null;
      if (form) window.setTimeout(() => opened.set(form, contentOf(form)), 0);
    };
    const warn = (event: BeforeUnloadEvent) => {
      if (!unsavedChanges()) return;
      event.preventDefault();
    };
    document.addEventListener("reset", noteAgain, true);
    // ActionForm saves in place (no reset): what it holds after saving is saved.
    document.addEventListener(FORM_SAVED_EVENT, noteAgain, true);
    window.addEventListener("beforeunload", warn);
    return () => {
      document.removeEventListener("reset", noteAgain, true);
      document.removeEventListener(FORM_SAVED_EVENT, noteAgain, true);
      window.removeEventListener("beforeunload", warn);
    };
  }, []);
  return null;
}

/**
 * A link away from a form step (Back, Skip for now, Continue) that asks first when something
 * typed there is not saved yet.
 */
export function LeaveLink({ href, className, children }: { href: string; className?: string; children: ReactNode }) {
  const router = useRouter();
  const [asking, setAsking] = useState(false);
  return (
    <>
      <Link
        href={href}
        className={className}
        onClick={(event) => {
          if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return;
          if (!unsavedChanges()) return;
          event.preventDefault();
          setAsking(true);
        }}
      >
        {children}
      </Link>
      <Dialog open={asking} onOpenChange={setAsking}>
        <DialogContent>
          <div className="mos-dialog-body">
            <DialogTitle className="pr-8 text-lg font-semibold">Leave without saving?</DialogTitle>
            <DialogDescription className="text-sm text-fg-muted">
              What you typed on this step is not saved yet. Stay and press the button to save it, or leave without it.
            </DialogDescription>
            <div className="flex flex-wrap justify-end gap-2">
              <Button variant="secondary" onClick={() => router.push(href)}>
                Leave without saving
              </Button>
              <DialogClose asChild>
                {/* The safe choice has focus first: Enter twice must not throw the typing away. */}
                <Button autoFocus>Stay on this step</Button>
              </DialogClose>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
