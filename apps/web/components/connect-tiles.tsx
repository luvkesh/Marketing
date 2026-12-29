import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
  Field,
  Input,
} from "@mos/ui";
import { CircleCheck } from "lucide-react";

import { connectWithToken, startSignInFrom } from "@/app/o/[org]/b/[brand]/integrations/actions";
import { ActionForm } from "@/components/action-form";
import { ChannelTile } from "@/components/channel-logo";
import { connectOffers, platformBrings, platformLabel, platformLogo, providerLabel, signInPick } from "@/lib/integrations";
import { SITE_NAME } from "@/lib/site";

type TokenField = { key: string; label: string; help?: string | null; secret: boolean };
type Offer = {
  platform: string;
  connectable: boolean;
  sign_in: string | null;
  token_sign_in?: { fields: TokenField[]; how_to: string } | null;
};

/**
 * One tile per platform a person connects themselves, each with one Connect button (library
 * part mos-connect-tile). A sign-in platform's button goes straight to the platform's own
 * sign-in page; a token platform's opens a short form with the platform's own help link. A
 * platform not open here yet says so plainly, without any setup talk meant for whoever runs
 * the app. `connected` counts the brand's connected accounts per platform. `returnTo`, a page
 * of the same brand (the guided setup), is where a sign-in sends the person back to.
 */
export function ConnectTiles({
  org,
  brand,
  connectors,
  connected,
  label = "Accounts you can connect",
  returnTo,
}: {
  org: string;
  brand: string;
  connectors: Offer[];
  connected: Map<string, number>;
  label?: string;
  returnTo?: string;
}) {
  const offers = connectOffers(connectors);
  return (
    <ul className="mos-connect-grid" aria-label={label}>
      {offers.map((c) => {
        const name = platformLabel(c.platform);
        const count = connected.get(c.platform) ?? 0;
        const state = !c.connectable ? "soon" : count > 0 ? "on" : "ready";
        return (
          <li key={c.platform} className="mos-connect-tile" data-state={state}>
            <div className="mos-connect-head">
              <ChannelTile channel={platformLogo(c.platform)} size={40} />
              <div className="min-w-0">
                <p className="mos-connect-name">{name}</p>
                {state === "soon" ? <Badge>Coming soon</Badge> : null}
                {state === "on" ? (
                  <span className="mos-connect-done">
                    <CircleCheck aria-hidden="true" />
                    {count === 1 ? "Connected" : `${count} connected`}
                  </span>
                ) : null}
              </div>
            </div>
            <p className="mos-connect-what">{platformBrings(c.platform)}</p>
            <div className="mos-connect-foot">
              {state === "soon" ? (
                <p className="mos-connect-how">
                  Not open yet: {SITE_NAME} is finishing its link with {c.sign_in ? providerLabel(c.sign_in) : name}.
                </p>
              ) : c.sign_in ? (
                <>
                  <ActionForm
                    action={startSignInFrom.bind(null, org, brand, c.platform, returnTo ?? null)}
                    submitLabel={count > 0 ? "Connect another" : "Connect"}
                    submitAriaLabel={count > 0 ? `Connect another ${name}` : `Connect ${name}`}
                    pendingLabel="Opening sign-in…"
                    variant={count > 0 ? "secondary" : "primary"}
                    className="flex flex-col gap-2"
                  />
                  <p className="mos-connect-how">
                    Sign in with {providerLabel(c.sign_in)}, then pick your {signInPick(c.platform)}.
                  </p>
                </>
              ) : c.token_sign_in ? (
                <TokenConnect org={org} brand={brand} platform={c.platform} spec={c.token_sign_in} again={count > 0} />
              ) : null}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function TokenConnect({
  org,
  brand,
  platform,
  spec,
  again,
}: {
  org: string;
  brand: string;
  platform: string;
  spec: { fields: TokenField[]; how_to: string };
  again: boolean;
}) {
  const name = platformLabel(platform);
  return (
    <Dialog place={`connect-${platform}`}>
      <DialogTrigger asChild>
        <Button variant={again ? "secondary" : "primary"} aria-label={again ? `Connect another ${name}` : `Connect ${name}`}>
          {again ? "Connect another" : "Connect"}
        </Button>
      </DialogTrigger>
      {/* Padding here, not on an inner box, so it replaces (not adds to) any the dialog class has. */}
      <DialogContent className="p-6 max-[400px]:p-5">
        <div className="flex flex-col gap-4">
          {/* Room on the right for the dialog's close button. */}
          <div className="flex items-center gap-3 pr-8">
            <ChannelTile channel={platformLogo(platform)} size={40} />
            <DialogTitle className="text-lg font-semibold">Connect {name}</DialogTitle>
          </div>
          <DialogDescription className="text-[0.8125rem] text-fg-muted">
            Copy this from {name}&apos;s own settings and paste it here. It is checked with {name}, then locked away:
            nobody can see it again, and your AI team never gets it.{" "}
            <a href={spec.how_to} target="_blank" rel="noreferrer" className="text-accent underline-offset-2 hover:underline">
              Where to find it, on {name}&apos;s help pages
            </a>
          </DialogDescription>
          <ActionForm
            action={connectWithToken.bind(
              null,
              org,
              brand,
              platform,
              spec.fields.map((f) => ({ key: f.key, label: f.label })),
            )}
            submitLabel={`Connect ${name}`}
            pendingLabel={`Checking with ${name}…`}
            resetOnSuccess
            className="flex flex-col gap-3"
          >
            {spec.fields.map((f) => (
              <Field key={f.key} id={`${platform}-${f.key}`} label={f.label} hint={f.help ?? undefined}>
                <Input
                  id={`${platform}-${f.key}`}
                  name={f.key}
                  type={f.secret ? "password" : "text"}
                  autoComplete="off"
                  spellCheck={false}
                  required
                  maxLength={2000}
                />
              </Field>
            ))}
          </ActionForm>
        </div>
      </DialogContent>
    </Dialog>
  );
}
