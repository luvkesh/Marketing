"use client";

import { Button, buttonVariants, cn, Field, Input } from "@mos/ui";

import { useResilientAction } from "@/lib/use-resilient-action";

import { choosePassword, type ResetState } from "./actions";

export function ResetForm({ token }: { token: string }) {
  // A page left open across an app update reloads into the new one (a password is never kept).
  const { state, formProps, pending } = useResilientAction<ResetState>(choosePassword, {});
  if (state.done) {
    return (
      <div className="flex flex-col gap-3">
        <p role="status" className="text-sm text-fg-muted">
          Your new password is saved. Sign in with it now.
        </p>
        <a href="/sign-in" className={cn(buttonVariants({ size: "lg" }), "w-full")}>
          Sign in
        </a>
      </div>
    );
  }
  return (
    <form {...formProps} className="flex flex-col gap-3">
      <input type="hidden" name="token" value={token} />
      <Field
        id="reset-password"
        label="New password"
        hint={state.error ? undefined : "At least 10 characters."}
        error={state.error}
      >
        <Input
          id="reset-password"
          name="password"
          type="password"
          autoComplete="new-password"
          minLength={10}
          required
          autoFocus
          aria-invalid={state.error ? "true" : undefined}
          aria-describedby={state.error ? "reset-password-error" : "reset-password-hint"}
        />
      </Field>
      <Button type="submit" size="lg" className="w-full" disabled={pending}>
        {pending ? "Saving…" : "Save my new password"}
      </Button>
    </form>
  );
}
