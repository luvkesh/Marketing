"use client";

import { InlineAlert } from "@mos/ui";
import { type ReactNode, useRef } from "react";

import { RESUMED_AFTER_UPDATE, useResilientAction } from "@/lib/use-resilient-action";

/**
 * The developer sign-in form. Its action redirects; a page left open across an app update
 * reloads into the new version (keeping the email) instead of showing the error screen.
 */
export function DevSignInForm({ action, children }: { action: (data: FormData) => Promise<void>; children: ReactNode }) {
  const formRef = useRef<HTMLFormElement>(null);
  const { state, formProps, resumed } = useResilientAction<{ error?: string }>(
    async (_state, data) => {
      await action(data);
      return {};
    },
    {},
    formRef,
    action,
  );
  return (
    <form ref={formRef} {...formProps} className="flex flex-col gap-4">
      {resumed ? <InlineAlert tone="info" title={RESUMED_AFTER_UPDATE} /> : null}
      {state.error ? <InlineAlert tone="warning" title={state.error} /> : null}
      {children}
    </form>
  );
}
