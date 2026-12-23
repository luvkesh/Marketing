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
  InlineAlert,
  Input,
} from "@mos/ui";
import { Building2, Mail, ShieldCheck } from "lucide-react";
import { type MouseEvent, type ReactNode, useEffect, useRef, useState } from "react";

import { type CompanySignInState, signInWithCompany } from "@/app/sign-in/actions";
import type { OwnSignInState } from "@/app/sign-in/own-actions";

import { SIGN_IN_PROVIDERS, type SignInProvider } from "@/lib/sign-in-providers";
import { RESUMED_AFTER_UPDATE, useResilientAction } from "@/lib/use-resilient-action";

import { BrandLogo } from "./brand-mark";
import { OwnSignIn } from "./own-sign-in";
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
  own = false,
  ownInitial,
  add = false,
}: {
  returnTo: string;
  id: string;
  providers: readonly SignInProvider[];
  heading?: ReactNode;
  intro?: ReactNode;
  titleAs?: "h1" | "h2" | "h3" | typeof DialogTitle;
  /** The app's own email sign-in screens (MOS_SIGN_IN_MODE=own) instead of the hosted page. */
  own?: boolean;
  /** Where a sign-in left off (a code or the authenticator app still to come). */
  ownInitial?: OwnSignInState;
  /** "Add another account": the sign-in is added beside the accounts already here. */
  add?: boolean;
}) {
  const [ownStep, setOwnStep] = useState<OwnSignInState["step"]>(ownInitial?.step ?? "email");
  const others = !own || ownStep === "email";
  const companyForm = useRef<HTMLFormElement>(null);
  const { state, formProps, pending, resumed } = useResilientAction<CompanySignInState>(
    signInWithCompany,
    {},
    companyForm,
  );
  const going = Boolean(state.go);
  useEffect(() => {
    if (state.go) window.location.assign(state.go);
  }, [state.go]);
  const emailHref = `/auth/login?${new URLSearchParams({ returnTo }).toString()}`;
  const fieldId = `${id}-company-email`;
  return (
    <div className="mos-signin">
      <div className="mos-signin-head">
        <Title className="mos-signin-title">
          <span className="sr-only">{heading ? null : "Welcome to "}</span>
          {heading ?? <BrandLogo id={`${id}-logo`} className="mos-logo mos-signin-logo" />}
        </Title>
        <p className="text-sm text-fg-muted">{intro ?? "Sign in, or create your account in a minute."}</p>
      </div>

      {others ? (
      <div className="flex flex-col gap-2.5">
        {providers.map((provider) => (
          <a
            key={provider}
            href={`/auth/login?${new URLSearchParams({ provider, returnTo, ...(add ? { add: "1" } : {}) }).toString()}`}
            className={cn(buttonVariants({ variant: "secondary", size: "lg" }), "w-full gap-2.5")}
          >
            <ProviderLogo provider={provider} />
            Continue with {SIGN_IN_PROVIDERS[provider].label}
          </a>
        ))}
        {own ? null : (
          <a href={emailHref} className={cn(buttonVariants({ size: "lg" }), "w-full gap-2")}>
            <Mail aria-hidden="true" className="size-4" />
            Continue with email
          </a>
        )}
      </div>
      ) : null}

      {own ? (
        <>
          {providers.length > 0 && others ? <p className="mos-signin-or">or</p> : null}
          <OwnSignIn id={id} returnTo={returnTo} initial={ownInitial} onStep={setOwnStep} add={add} />
        </>
      ) : null}

      {others ? <p className="mos-signin-or">or</p> : null}

      {others ? (
      <form ref={companyForm} {...formProps} className="flex flex-col gap-3">
        {resumed ? <InlineAlert tone="info" title={RESUMED_AFTER_UPDATE} /> : null}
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
      ) : null}

      {/* Later steps of the own screens say this themselves (setting up the second step). */}
      {others ? (
        <p className="mos-signin-note">
          <ShieldCheck aria-hidden="true" className="size-3.5" />
          Every account uses two-step sign-in. Company accounts use your company&apos;s own.
        </p>
      ) : null}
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
  returnTo = "/o?open=1",
  own = false,
}: {
  className?: string;
  children: ReactNode;
  providers: readonly SignInProvider[];
  returnTo?: string;
  own?: boolean;
}) {
  const [open, setOpen] = useState(false);
  // Closing the pop-up returns focus to the link that opened it, so the keyboard keeps its place.
  const opener = useRef<HTMLAnchorElement>(null);
  const onClick = (event: MouseEvent<HTMLAnchorElement>) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
    event.preventDefault();
    setOpen(true);
  };
  return (
    <>
      <a
        ref={opener}
        href={`/sign-in?${new URLSearchParams({ returnTo }).toString()}`}
        className={className}
        onClick={onClick}
        aria-haspopup="dialog"
      >
        {children}
      </a>
      <Dialog open={open} onOpenChange={setOpen}>
        {/* Focus the pop-up itself, not its first field: Radix skips the "Continue with email"
            link and would focus the company email box, opening the phone keyboard over it. */}
        <DialogContent
          onOpenAutoFocus={(event) => {
            event.preventDefault();
            (event.currentTarget as HTMLElement | null)?.focus();
          }}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            opener.current?.focus();
          }}
        >
          <DialogDescription className="sr-only">Sign in or create your AutoGrow X account.</DialogDescription>
          {open ? <SignInPanel id="signin-pop" returnTo={returnTo} providers={providers} titleAs={DialogTitle} own={own} /> : null}
        </DialogContent>
      </Dialog>
    </>
  );
}
