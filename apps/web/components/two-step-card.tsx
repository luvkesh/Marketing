"use client";

import { Button, Card, Field, InlineAlert, Input } from "@mos/ui";
import { useState, useTransition } from "react";

import type { FormState } from "@/lib/form";

import { ActionForm } from "./action-form";

export interface TwoStepLabels {
  title: string;
  body: string;
  onForEveryone: string;
  neededForSensitive: string;
  start: string;
  starting: string;
  scan: string;
  qrAlt: string;
  typeInstead: string;
  code: string;
  codeHint: string;
  confirm: string;
  confirming: string;
  cancel: string;
  turnOff: string;
  turningOff: string;
  turnOffHint: string;
  expires: string;
}

type Setup = { ticket: string; secret: string; qr: string; expiresIn: number } | { error: string };

/**
 * Two-step sign-in in Preferences: on (with when), or off with a Turn on button that shows a
 * QR code for the person's authenticator app and asks for its first code. Nothing is saved
 * until that code is checked, so leaving half-way changes nothing.
 */
export function TwoStepCard({
  on,
  since,
  requiredForEveryone,
  neededForSensitive,
  labels,
  start,
  confirm,
  turnOff,
}: {
  on: boolean;
  /** Already formatted for the person's language and time zone. */
  since: string | null;
  requiredForEveryone: boolean;
  neededForSensitive: boolean;
  labels: TwoStepLabels;
  start: () => Promise<Setup>;
  confirm: (ticket: string, state: FormState, form: FormData) => Promise<FormState>;
  turnOff: (state: FormState) => Promise<FormState>;
}) {
  const [setup, setSetup] = useState<Setup | null>(null);
  const [pending, startTransition] = useTransition();

  return (
    <Card className="flex flex-col gap-3" role="region" aria-label={labels.title}>
      <h2 className="text-base font-semibold">{labels.title}</h2>
      <p className="text-sm text-fg-muted">{labels.body}</p>
      {neededForSensitive ? <p className="text-[13px] text-fg-muted">{labels.neededForSensitive}</p> : null}

      {on ? (
        <>
          <InlineAlert tone="success" title={requiredForEveryone ? labels.onForEveryone : (since ?? labels.onForEveryone)} />
          {requiredForEveryone ? null : (
            <>
              <p className="text-[13px] text-fg-muted">{labels.turnOffHint}</p>
              <ActionForm action={turnOff} submitLabel={labels.turnOff} pendingLabel={labels.turningOff} variant="secondary" />
            </>
          )}
        </>
      ) : setup && "ticket" in setup ? (
        <div className="flex flex-col gap-4">
          <p className="text-sm">{labels.scan}</p>
          {/* eslint-disable-next-line @next/next/no-img-element -- an SVG made by our own API, shown as an image so nothing in it can run */}
          <img src={setup.qr} alt={labels.qrAlt} width={200} height={200} className="rounded border border-border bg-white p-2" />
          <div className="flex flex-col gap-1">
            <p className="text-[13px] text-fg-muted">{labels.typeInstead}</p>
            <code className="select-all font-mono text-sm tracking-wider">{setup.secret}</code>
          </div>
          <ActionForm
            action={confirm.bind(null, setup.ticket)}
            submitLabel={labels.confirm}
            pendingLabel={labels.confirming}
            onSuccess={() => setSetup(null)}
          >
            <Field id="two-step-code" label={labels.code} hint={labels.codeHint}>
              <Input
                id="two-step-code"
                name="code"
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="[0-9 ]{6,7}"
                maxLength={7}
                required
                className="max-w-[10rem]"
              />
            </Field>
          </ActionForm>
          <p className="text-[13px] text-fg-muted">{labels.expires}</p>
          <div>
            <Button type="button" variant="ghost" onClick={() => setSetup(null)}>
              {labels.cancel}
            </Button>
          </div>
        </div>
      ) : (
        <>
          {setup && "error" in setup ? <InlineAlert tone="danger" title={setup.error} /> : null}
          <div>
            <Button
              type="button"
              disabled={pending}
              onClick={() => startTransition(async () => setSetup(await start()))}
            >
              {pending ? labels.starting : labels.start}
            </Button>
          </div>
        </>
      )}
    </Card>
  );
}
