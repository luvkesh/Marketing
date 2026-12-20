"use client";

import {
  Button,
  buttonVariants,
  cn,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  Field,
  Input,
} from "@mos/ui";
import { Building2, Mail, ShieldCheck } from "lucide-react";
import { type MouseEvent, type ReactNode, useActionState, useEffect, useState } from "react";

import { type CompanySignInState, signInWithCompany } from "@/app/sign-in/actions";

import { SIGN_IN_PROVIDERS, type SignInProvider } from "@/lib/sign-in-providers";

import { BrandGlyph } from "./brand-mark";
import { ProviderLogo } from "./provider-logos";

/**
 * The sign-in panel (owner, 2026-12-20): continue with Google, Apple or Microsoft (those
 * switched on), or with email at the login provider (password, email code and two-step
 * sign-in happen on its secure page), or sign in with your company (single sign-on) by work
 * email. Used in the pop-up and on /sign-in.
 */
export function SignInPanel({
  returnTo,
  id,
  providers,
  heading,
  intro,
  titleAs: Title = "h1",
}: {
  returnTo: string;
  id: string;
  providers: readonly SignInProvider[];
  heading?: ReactNode;
  intro?: ReactNode;
  titleAs?: "h1" | "h2" | "h3" | typeof DialogTitle;
}) {
  const [state, action, pending] = useActionState<CompanySignInState, FormData>(signInWithCompany, {});
  const going = Boolean(state.go);
  useEffect(() => {
    if (state.go) window.location.assign(state.go);
  }, [state.go]);
  const emailHref = `/auth/login?${new URLSearchParams({ returnTo }).toString()}`;
  const fieldId = `${id}-company-email`;
  return (
    <div className="mos-signin">
      <div className="mos-signin-head">
        <span className="mos-signin-mark" aria-hidden="true">
          <BrandGlyph id={`${id}-mark`} size={40} />
        </span>
        <Title className="text-xl font-semibold tracking-tight">{heading ?? "Welcome to AutoGrow X"}</Title>
        <p className="text-sm text-fg-muted">{intro ?? "Sign in, or create your account in a minute."}</p>
      </div>

      <div className="flex flex-col gap-2.5">
        {providers.map((provider) => (
          <a
            key={provider}
            href={`/auth/login?${new URLSearchParams({ provider, returnTo }).toString()}`}
            className={cn(buttonVariants({ variant: "secondary", size: "lg" }), "w-full gap-2.5")}
          >
            <ProviderLogo provider={provider} />
            Continue with {SIGN_IN_PROVIDERS[provider].label}
          </a>
        ))}
        <a href={emailHref} className={cn(buttonVariants({ size: "lg" }), "w-full gap-2")}>
          <Mail aria-hidden="true" className="size-4" />
          Continue with email
        </a>
      </div>

      <p className="mos-signin-or">or</p>

      <form action={action} className="flex flex-col gap-3">
        <input type="hidden" name="returnTo" value={returnTo} />
        <Field
          id={fieldId}
          label="Sign in with your company (SSO)"
          hint={state.error ? undefined : "Use your work email. We'll take you to your company's sign-in page."}
          error={state.error}
        >
          <Input
            id={fieldId}
            name="email"
            type="email"
            required
            autoComplete="email"
            placeholder="name@company.com"
            defaultValue={state.email}
            key={state.email ?? ""}
            aria-invalid={state.error ? "true" : undefined}
            aria-describedby={state.error ? `${fieldId}-error` : `${fieldId}-hint`}
          />
        </Field>
        <Button type="submit" variant="secondary" size="lg" className="w-full gap-2" disabled={pending || going}>
          <Building2 aria-hidden="true" className="size-4" />
          {going ? "Taking you to your company…" : pending ? "Finding your company…" : "Continue with SSO"}
        </Button>
      </form>

      <p className="mos-signin-note">
        <ShieldCheck aria-hidden="true" className="size-3.5" />
        Every account uses two-step sign-in. Company accounts use your company&apos;s own.
      </p>
    </div>
  );
}

/**
 * A link to /sign-in that opens the sign-in pop-up instead, when scripts run. Without them
 * (or with a modifier key, to open it in a new tab) it is an ordinary link to the page.
 */
export function SignInLink({
  className,
  children,
  providers,
  returnTo = "/o",
}: {
  className?: string;
  children: ReactNode;
  providers: readonly SignInProvider[];
  returnTo?: string;
}) {
  const [open, setOpen] = useState(false);
  const onClick = (event: MouseEvent<HTMLAnchorElement>) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
    event.preventDefault();
    setOpen(true);
  };
  return (
    <>
      <a href={`/sign-in?${new URLSearchParams({ returnTo }).toString()}`} className={className} onClick={onClick} aria-haspopup="dialog">
        {children}
      </a>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogDescription className="sr-only">Sign in or create your AutoGrow X account.</DialogDescription>
          {open ? <SignInPanel id="signin-pop" returnTo={returnTo} providers={providers} titleAs={DialogTitle} /> : null}
        </DialogContent>
      </Dialog>
    </>
  );
}
