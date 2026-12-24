import { Badge, Card, EmptyState, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { platformLabel, providerLabel, signInMessage, signInOpen, signInReturn } from "@/lib/integrations";

import { connectAllFromSignIn, connectFromSignIn, startSignInFrom } from "../../actions";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";


/** After a platform sign-in: the accounts it can read, each connected on its own. */
export default async function SignIn({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string; signIn: string }>;
  searchParams: Promise<{ problem?: string; back?: string }>;
}) {
  const { org, brand, signIn } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const { problem, back: from } = await searchParams;
  const integrations = `/o/${org}/b/${brand}/integrations`;
  const here = `${integrations}/sign-ins/${signIn}`;
  const client = await api(here);
  const s = data(
    await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations/sign-ins/{sign_in_id}", {
      params: { path: { org_id: org, brand_id: brand, sign_in_id: signIn } },
    }),
    here,
  );
  const platform = platformLabel(s.platform);
  const provider = providerLabel(s.provider);
  const open = signInOpen(s, new Date());
  // A repeated answer for a sign-in that already worked is not worth a warning.
  const message = s.status === "signed_in" ? null : signInMessage(problem ?? s.error);
  const waiting = open ? s.accounts.filter((a) => !a.connected_account_id) : [];
  // Started from the guided setup: back there first, Connected accounts beside it.
  const home = signInReturn(from, org, brand);
  const back = home ? (
    <span className="inline-flex flex-wrap gap-x-4 gap-y-1">
      <Link className="text-sm font-medium text-accent underline" href={home.href}>
        {home.label}
      </Link>
      <Link className="text-sm font-medium text-accent underline" href={integrations}>
        See connected accounts
      </Link>
    </span>
  ) : (
    <Link className="text-sm font-medium text-accent underline" href={integrations}>
      Back to connected accounts
    </Link>
  );
  // A sign-in that can no longer connect: a new one, coming back to the same place.
  const again = (
    <ActionForm
      action={startSignInFrom.bind(null, org, brand, s.platform, home?.href ?? null)}
      submitLabel={`Sign in to ${provider} again`}
      pendingLabel="Opening sign-in…"
      variant="secondary"
      className="flex flex-col gap-2"
    />
  );

  return (
    <>
      <PageHeader
        title={`Connect ${platform} accounts`}
        description={`Pick the accounts this brand uses from your ${provider} sign-in. Each connection passes your controls first, so a pause or a missing permission stops it. The sign-in is stored encrypted and kept locked; your AI team never sees it.`}
      />
      <div className="flex max-w-3xl flex-col gap-4">
        {s.status === "signed_in" ? (
          <p className="text-sm text-fg-muted">
            {open
              ? `Signed in with ${provider}. You can connect accounts from this sign-in until ${when(s.expires_at)}.`
              : "This sign-in can no longer connect accounts. Accounts already connected keep syncing; sign in again to add more."}
          </p>
        ) : null}
        {s.status === "signed_in" && !open ? <div>{again}</div> : null}
        {s.status === "failed" ? (
          <InlineAlert tone="danger" title={message ?? "The sign-in did not work."}>
            <span className="flex flex-col items-start gap-3">
              <span>Nothing was stored. {back}</span>
              {again}
            </span>
          </InlineAlert>
        ) : null}
        {s.status === "expired" ? (
          <InlineAlert
            tone="warning"
            title={message ?? (s.signed_in_at ? "This sign-in can no longer connect accounts." : "This sign-in expired before it was used.")}
          >
            <span className="flex flex-col items-start gap-3">
              <span>
                {s.signed_in_at ? `Sign in to ${provider} again to connect an account.` : "Nothing was stored."} {back}
              </span>
              {again}
            </span>
          </InlineAlert>
        ) : null}
        {s.status === "started" ? (
          <InlineAlert tone="warning" title={message ?? `Waiting for you to return from ${provider}.`}>
            {back}
          </InlineAlert>
        ) : null}
        {s.status === "signed_in" && s.accounts.length === 0 ? (
          <Card>
            <EmptyState title="No accounts">This sign-in did not list any accounts.</EmptyState>
          </Card>
        ) : null}
        {waiting.length > 1 ? (
          <Card role="region" aria-label="Connect them all" className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm">
              {`${waiting.length} accounts found. Connect them all at once, or pick below.`}
            </p>
            <ActionForm
              action={connectAllFromSignIn.bind(null, org, brand, signIn, waiting.map((a) => a.account_ref))}
              submitLabel={`Connect all ${waiting.length}`}
              pendingLabel="Connecting…"
              className="flex flex-col gap-2"
            />
          </Card>
        ) : null}
        {s.accounts.map((a) => (
          <Card key={a.account_ref} role="region" aria-label={`${a.display_name} choice`} className="flex flex-col gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="font-medium">{a.display_name}</h2>
              {a.connected_account_id ? <Badge tone="success">Connected</Badge> : null}
            </div>
            {/* The platform's own id only as a small second line: the name is what people know. */}
            {a.detail ? <p className="text-[0.8125rem] text-fg-muted">{a.detail}</p> : null}
            <p className="break-all text-[0.75rem] text-fg-muted">ID {a.account_ref}</p>
            {a.connected_account_id ? (
              <p className="text-[0.8125rem] text-success">
                {`${a.display_name} is connected. Its numbers are read automatically every few hours.`}
              </p>
            ) : null}
            {!a.connected_account_id && open ? (
              <ActionForm
                action={connectFromSignIn.bind(null, org, brand, signIn, a.account_ref)}
                submitLabel="Connect"
                pendingLabel="Connecting…"
                variant={waiting.length === 1 ? "primary" : "secondary"}
                className="flex flex-col gap-2"
              />
            ) : null}
          </Card>
        ))}
        {s.status === "signed_in" ? <div>{back}</div> : null}
      </div>
    </>
  );
}
