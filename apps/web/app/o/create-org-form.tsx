"use client";

import { Button, Field, InlineAlert, Input } from "@mos/ui";
import { useActionState } from "react";

import { createOrganization, type FormState } from "./actions";

export function CreateOrganizationForm() {
  const [state, action, pending] = useActionState<FormState, FormData>(createOrganization, {});
  return (
    <form action={action} className="flex flex-col gap-4">
      {state.error ? <InlineAlert tone="danger" title={state.error} /> : null}
      <Field id="name" label="Company name" hint="The legal or trading name of the business.">
        <Input id="name" name="name" required maxLength={200} />
      </Field>
      <Field id="brand_name" label="First brand" hint="You can add more brands later.">
        <Input id="brand_name" name="brand_name" required maxLength={200} />
      </Field>
      <p className="text-[13px] text-fg-muted">Defaults: INR, Asia/Kolkata. Change them in settings.</p>
      <Button type="submit" disabled={pending}>
        {pending ? "Creating…" : "Create organization"}
      </Button>
    </form>
  );
}
