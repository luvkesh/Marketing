"use client";

import { Button, Field, InlineAlert, Input } from "@mos/ui";
import { useActionState, useTransition } from "react";

import { createOrganization, type FormState } from "./actions";

export function CreateOrganizationForm() {
  const [state, action, pending] = useActionState<FormState, FormData>(createOrganization, {});
  const [, startTransition] = useTransition();
  return (
    // Submitted through a transition, not `<form action>`: React resets a form after an
    // action, so a refused name used to clear what the person typed.
    <form
      onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        startTransition(() => action(data));
      }}
      className="flex flex-col gap-4"
    >
      {state.error ? <InlineAlert tone="danger" title={state.error} /> : null}
      <Field id="name" label="Company name" hint="The name your customers know you by.">
        <Input id="name" name="name" required maxLength={200} className="h-12 text-[15px]" autoComplete="organization" />
      </Field>
      <Field id="brand_name" label="First brand" hint="Often the same as the company. You can add more brands later.">
        <Input id="brand_name" name="brand_name" required maxLength={200} className="h-12 text-[15px]" />
      </Field>
      <p className="text-[13px] text-fg-muted">Starts in Indian rupees and India time. You can change both in Settings.</p>
      <Button type="submit" size="lg" className="mt-1 w-full" disabled={pending}>
        {pending ? "Creating…" : "Create organization"}
      </Button>
    </form>
  );
}
