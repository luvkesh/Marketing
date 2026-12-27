"use client";

import { Button, Field, InlineAlert, Input } from "@mos/ui";
import { ArrowLeft, Mail, MessageCircle, MessageSquareText, Smartphone } from "lucide-react";
import { Fragment, useEffect, useRef, useSyncExternalStore } from "react";

import { type OwnSignInState, ownSignIn } from "@/app/sign-in/own-actions";
import { guessCountry, phoneExample } from "@/lib/countries";
import { RESUMED_AFTER_UPDATE, useResilientAction } from "@/lib/use-resilient-action";

const noChange = () => () => undefined;
// No business is open at sign-in: the example number is from the country the browser is in
// (its time zone, else its language), and none is named on the server.
const browserExample = () =>
  phoneExample(guessCountry(Intl.DateTimeFormat().resolvedOptions().timeZone, navigator.languages));
const noExample = () => null;

/**
 * The app's own sign-in screens on the WorkOS API (owner, 2026-12-20: "use the WorkOS API with
 * custom UI"): email, then a password or a code emailed to you, a new account, the email
 * check, and two-step sign-in with an authenticator app (scan the QR code once, then type its
 * code). WorkOS keeps the passwords and checks every code; the server action (own-actions.ts)
 * talks to it. `onStep` tells the panel when a step after the email is showing, so it can hide
 * the other ways to sign in.
 */
export function OwnSignIn({
  id,
  returnTo,
  initial,
  onStep,
  add = false,
}: {
  id: string;
  returnTo: string;
  initial?: OwnSignInState;
  /** From "Add another account": the sign-in is added beside the accounts already here. */
  add?: boolean;
  onStep?: (step: OwnSignInState["step"]) => void;
}) {
  const formRef = useRef<HTMLFormElement>(null);
  // A page left open across an app update reloads into the new one and keeps the email.
  const { state, formProps, pending, resumed } = useResilientAction<OwnSignInState>(
    ownSignIn,
    initial ?? { step: "email" },
    formRef,
  );
  const going = Boolean(state.go);
  useEffect(() => {
    if (state.go) window.location.assign(state.go);
  }, [state.go]);
  useEffect(() => {
    onStep?.(state.step);
  }, [state.step, onStep]);
  // A new step's code box takes the typing straight away ("Email me a code instead" leaves
  // the pressed button gone and the focus nowhere otherwise).
  useEffect(() => {
    document.getElementById(`${id}-code`)?.focus();
  }, [state.step, id]);
  const busy = pending || going;
  const example = useSyncExternalStore(noChange, browserExample, noExample);
  const errorId = `${id}-own-error`;
  const email = state.email ?? "";
  // The sign-up step has two fields: put its message under the one it is about.
  const emailError = state.errorOn === "email" ? state.error : undefined;
  const passwordError = state.errorOn === "email" ? undefined : state.error;

  const who = (
    <div className="mos-signin-who">
      <span>{email}</span>
      <Button type="submit" name="intent" value="back" variant="ghost" size="sm" formNoValidate disabled={busy}>
        Change
      </Button>
    </div>
  );
  const notice = state.notice ? (
    <p role="status" className="text-sm text-fg-muted">
      {state.notice}
    </p>
  ) : null;
  const code = (label: string, hint: string) => (
    <Field id={`${id}-code`} label={label} hint={state.error ? undefined : hint} error={state.error}>
      <Input
        id={`${id}-code`}
        name="code"
        inputMode="numeric"
        autoComplete="one-time-code"
        // No pattern: a pasted "123 456" is fine, the server drops the space (lib/sign-in-code.ts).
        maxLength={11}
        required
        autoFocus
        className="mos-signin-code"
        aria-invalid={state.error ? "true" : undefined}
        aria-describedby={state.error ? `${id}-code-error` : `${id}-code-hint`}
      />
    </Field>
  );

  let body;
  switch (state.step) {
    case "password":
      body = (
        <>
          <DefaultSubmit intent="password" busy={busy} />
          {who}
          {notice}
          <Field id={`${id}-password`} label="Password" error={state.error}>
            <Input
              id={`${id}-password`}
              name="password"
              type="password"
              autoComplete="current-password"
              autoFocus
              aria-invalid={state.error ? "true" : undefined}
              aria-describedby={state.error ? `${id}-password-error` : undefined}
            />
          </Field>
          <Button type="submit" name="intent" value="password" size="lg" className="w-full" disabled={busy}>
            {going ? "Signing you in…" : pending ? "Checking…" : "Sign in"}
          </Button>
          <Button type="submit" name="intent" value="send_code" variant="secondary" size="lg" className="w-full gap-2" formNoValidate disabled={busy}>
            <Mail aria-hidden="true" className="size-4" />
            Email me a code instead
          </Button>
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <Button type="submit" name="intent" value="forgot" variant="link" formNoValidate disabled={busy}>
              Forgot password?
            </Button>
            <Button type="submit" name="intent" value="sign_up_start" variant="link" formNoValidate disabled={busy}>
              New here? Create an account
            </Button>
          </div>
        </>
      );
      break;
    case "code":
      body = (
        <>
          <DefaultSubmit intent="code" busy={busy} />
          {who}
          {notice}
          {code("Code from the email", "It has 6 digits and works for 10 minutes.")}
          <Button type="submit" name="intent" value="code" size="lg" className="w-full" disabled={busy}>
            {going ? "Signing you in…" : pending ? "Checking…" : "Sign in"}
          </Button>
          <Button type="submit" name="intent" value="send_code" variant="link" formNoValidate disabled={busy} className="self-center text-sm">
            Send a new code
          </Button>
        </>
      );
      break;
    case "sign_up":
      body = (
        <>
          <Field id={`${id}-new-email`} label="Email" error={emailError}>
            <Input
              id={`${id}-new-email`}
              name="email"
              type="email"
              autoComplete="email"
              required
              defaultValue={email}
              aria-invalid={emailError ? "true" : undefined}
              aria-describedby={emailError ? `${id}-new-email-error` : undefined}
            />
          </Field>
          <Field
            id={`${id}-new-password`}
            label="Choose a password"
            hint={passwordError ? undefined : "At least 10 characters."}
            error={passwordError}
          >
            <Input
              id={`${id}-new-password`}
              name="password"
              type="password"
              autoComplete="new-password"
              minLength={10}
              required
              autoFocus
              aria-invalid={passwordError ? "true" : undefined}
              aria-describedby={passwordError ? `${id}-new-password-error` : `${id}-new-password-hint`}
            />
          </Field>
          <Button type="submit" name="intent" value="sign_up" size="lg" className="w-full" disabled={busy}>
            {pending ? "Creating your account…" : "Create account"}
          </Button>
          <BackButton busy={busy} />
        </>
      );
      break;
    case "verify":
      body = (
        <>
          <p className="text-sm text-fg-muted">
            We emailed a code to <strong className="text-fg">{email}</strong> to check it&apos;s yours.
          </p>
          {code("Code from the email", "It has 6 digits.")}
          <Button type="submit" name="intent" value="verify" size="lg" className="w-full" disabled={busy}>
            {going ? "Signing you in…" : pending ? "Checking…" : "Confirm my email"}
          </Button>
          <Button type="submit" name="intent" value="verify_resend" variant="link" formNoValidate disabled={busy} className="self-center text-sm">
            Send a new code
          </Button>
          <BackButton busy={busy} />
        </>
      );
      break;
    case "enrol":
      body = state.qr ? (
        <>
          <p className="text-sm text-fg-muted">
            Every account uses two-step sign-in. Scan this with an authenticator app (Google Authenticator, Microsoft
            Authenticator, 1Password or similar), then type the code it shows.
          </p>
          {/* A data: image straight from WorkOS; next/image adds nothing for it. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={state.qr} alt="QR code to add AutoGrow X to your authenticator app" className="mos-signin-qr" />
          {state.secret ? (
            <p className="mos-signin-secret">
              <span className="sr-only">Or type this setup key: </span>
              {state.secret}
            </p>
          ) : null}
          {code("Code from your authenticator app", "It has 6 digits and changes every 30 seconds.")}
          <Button type="submit" name="intent" value="app_code" size="lg" className="w-full" disabled={busy}>
            {going ? "Signing you in…" : pending ? "Checking…" : "Turn on two-step and sign in"}
          </Button>
          <BackButton busy={busy} />
        </>
      ) : (
        <>
          <p className="text-sm text-fg-muted">
            Every account uses two-step sign-in. Set up an authenticator app on your phone; it takes a minute.
          </p>
          {state.error ? <p className="text-sm text-danger" id={errorId}>{state.error}</p> : null}
          <Button type="submit" name="intent" value="enrol_start" size="lg" className="w-full" disabled={busy}>
            {pending ? "Getting it ready…" : "Set up my authenticator app"}
          </Button>
          <BackButton busy={busy} />
        </>
      );
      break;
    case "app_code":
      body = (
        <>
          <p className="text-sm text-fg-muted">Open your authenticator app and type the code for AutoGrow X.</p>
          {code("Code from your authenticator app", "It has 6 digits and changes every 30 seconds.")}
          <Button type="submit" name="intent" value="app_code" size="lg" className="w-full" disabled={busy}>
            {going ? "Signing you in…" : pending ? "Checking…" : "Sign in"}
          </Button>
          <BackButton busy={busy} />
        </>
      );
      break;
    case "second_choose": {
      const choices = state.methods ?? [];
      const channels = state.channels ?? [];
      body =
        choices.length > 0 ? (
          <>
            <p className="text-sm text-fg-muted">Every account uses two-step sign-in. How should we check it&apos;s you?</p>
            {state.error ? (
              <p role="alert" className="text-sm text-danger">
                {state.error}
              </p>
            ) : null}
            {choices.map((choice) => (
              <Button
                key={choice.method}
                type="submit"
                name="intent"
                value={`second_start:${choice.method}`}
                variant="secondary"
                size="lg"
                className="w-full justify-start gap-2.5"
                disabled={busy}
              >
                <MethodIcon method={choice.method} />
                {METHOD_LABEL[choice.method]}
                {choice.sentTo ? <span className="ml-auto text-fg-muted">{choice.sentTo}</span> : null}
              </Button>
            ))}
            <BackButton busy={busy} />
          </>
        ) : (
          <>
            <p className="text-sm text-fg-muted">
              Every account uses two-step sign-in. Add your mobile number and we&apos;ll send a code to it each time you
              sign in.
            </p>
            <Field id={`${id}-number`} label="Mobile number" hint={state.error ? undefined : example ? `With the country code, like ${example}.` : "With the country code, starting with +."} error={state.error}>
              <Input
                id={`${id}-number`}
                name="number"
                type="tel"
                inputMode="tel"
                autoComplete="tel"
                placeholder={example ?? undefined}
                required
                autoFocus
                aria-invalid={state.error ? "true" : undefined}
                aria-describedby={state.error ? `${id}-number-error` : `${id}-number-hint`}
              />
            </Field>
            {channels.map((channel) => (
              <Button key={channel} type="submit" name="intent" value={`phone_start:${channel}`} size="lg" variant={channel === channels[0] ? "primary" : "secondary"} className="w-full gap-2" disabled={busy}>
                <MethodIcon method={channel} />
                {channel === "whatsapp" ? "Send me a code on WhatsApp" : "Text me a code"}
              </Button>
            ))}
            {channels.length === 0 ? (
              <p role="alert" className="text-sm text-danger">
                Codes by text or WhatsApp aren&apos;t switched on yet.{" "}
                {state.contact ? (
                  <>
                    Please write to{" "}
                    <a href={`mailto:${state.contact}`} className="font-medium underline">
                      {state.contact}
                    </a>
                    .
                  </>
                ) : (
                  "Please contact us."
                )}
              </p>
            ) : null}
            <BackButton busy={busy} />
          </>
        );
      break;
    }
    case "second_code":
      body = (
        <>
          <p role="status" className="text-sm text-fg-muted">
            {state.method === "app"
              ? "Open your authenticator app and type the code for AutoGrow X."
              : `We sent a 6-digit code ${state.method === "whatsapp" ? "on WhatsApp" : "by text"}${state.sentTo ? ` to ${state.sentTo}` : ""}.`}
          </p>
          {code(state.method === "app" ? "Code from your authenticator app" : "Code we sent you", "It has 6 digits.")}
          <Button type="submit" name="intent" value="second_code" size="lg" className="w-full" disabled={busy}>
            {going ? "Signing you in…" : pending ? "Checking…" : "Sign in"}
          </Button>
          <Button type="submit" name="intent" value="second_other" variant="link" formNoValidate disabled={busy} className="self-center text-sm">
            Use another way
          </Button>
        </>
      );
      break;
    case "reset_sent":
      body = (
        <>
          <p role="status" className="text-sm text-fg-muted">
            If <strong className="text-fg">{email}</strong> has an account, we&apos;ve emailed it a link to choose a new
            password. The link works for a short while.
          </p>
          <BackButton busy={busy} label="Back to sign in" />
        </>
      );
      break;
    default:
      body = (
        <>
          <Field id={`${id}-email`} label="Email" error={state.error}>
            <Input
              id={`${id}-email`}
              name="email"
              type="email"
              autoComplete="email"
              placeholder="name@company.com"
              required
              defaultValue={email}
              key={email}
              aria-invalid={state.error ? "true" : undefined}
              aria-describedby={state.error ? `${id}-email-error` : undefined}
            />
          </Field>
          <Button type="submit" name="intent" value="email" size="lg" className="w-full gap-2" disabled={busy}>
            <Mail aria-hidden="true" className="size-4" />
            Continue with email
          </Button>
        </>
      );
  }

  return (
    <form ref={formRef} {...formProps} className="flex flex-col gap-3">
      {resumed ? <InlineAlert tone="info" title={RESUMED_AFTER_UPDATE} /> : null}
      <input type="hidden" name="returnTo" value={returnTo} />
      {add ? <input type="hidden" name="add" value="1" /> : null}
      {state.step !== "email" && state.step !== "sign_up" ? <input type="hidden" name="email" value={email} /> : null}
      {/* Each step has its own boxes. Without the key React keeps a box that stands in the same place
          in the next step, and the password just typed shows as plain text in the code box. */}
      <Fragment key={state.step}>{body}</Fragment>
    </form>
  );
}

const METHOD_LABEL = {
  app: "Code from my authenticator app",
  sms: "Text me a code",
  whatsapp: "Send me a code on WhatsApp",
} as const;

function MethodIcon({ method }: { method: keyof typeof METHOD_LABEL }) {
  const Icon = method === "app" ? Smartphone : method === "whatsapp" ? MessageCircle : MessageSquareText;
  return <Icon aria-hidden="true" className="size-4" />;
}

/**
 * Enter in a field presses a form's first submit button. On the steps that start with the
 * email and its "Change" button, that would go back to the email step instead of signing in,
 * so an unseen copy of the step's own button comes first.
 */
function DefaultSubmit({ intent, busy }: { intent: string; busy: boolean }) {
  return (
    <button type="submit" name="intent" value={intent} className="sr-only" tabIndex={-1} aria-hidden="true" disabled={busy}>
      Continue
    </button>
  );
}

function BackButton({ busy, label = "Back" }: { busy: boolean; label?: string }) {
  return (
    <Button type="submit" name="intent" value="back" variant="ghost" size="md" className="gap-1.5 self-center" formNoValidate disabled={busy}>
      <ArrowLeft aria-hidden="true" className="size-4" />
      {label}
    </Button>
  );
}
