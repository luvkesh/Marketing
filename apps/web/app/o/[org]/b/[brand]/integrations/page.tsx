import { Badge, Card, Disclosure, EmptyState, Field, InlineAlert, Input, PageHeader, Select, Term } from "@mos/ui";
import { Plug } from "lucide-react";

import { ActionForm } from "@/components/action-form";
import { ChannelTile } from "@/components/channel-logo";
import { ConnectByIdFields } from "@/components/connect-by-id-fields";
import { ConnectTiles } from "@/components/connect-tiles";
import { accountCampaignsNote } from "@/lib/ads";
import { can, rightsIn, roleIn, whoCan } from "@/lib/roles";
import { api, data, ownRoles } from "@/lib/api";
import { FRESHNESS_LABEL, FRESHNESS_TONE, freshnessDetail, freshnessOf } from "@/lib/freshness";
import {
  channelName,
  accountIdHint,
  connectOffers,
  directlyConnectable,
  platformLabel,
  platformLogo,
  providerLabel,
  readsLine,
  resourceName,
  statusLabel,
  statusTone,
  syncWindow,
} from "@/lib/integrations";

import { connectAccount, revokeAccount, startSignIn, syncAccount } from "./actions";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime, todayIn } from "@/lib/when";

import { ConfirmAction } from "@/components/confirm-action";
import { disconnectQuestion, lastProblem } from "@/lib/integrations";

export default async function Integrations({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const client = await api(`/o/${org}/b/${brand}/integrations`);
  const path = { params: { path: { org_id: org, brand_id: brand } } };
  const [connectors, accounts, sources, me, roles] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/connectors", { params: { path: { org_id: org } } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/sources", path).then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
    ownRoles(client, org),
  ]);
  // Who connects accounts, named from the rights (the business's own roles too).
  const whoConnects = whoCan("integrations.manage", { roles, reader: roleIn(me, org) });
  // Connecting and syncing are for the roles that may: others read the page only.
  const rights = rightsIn(me, org);
  const canManage = can(rights, "integrations.manage");
  const canSync = can(rights, "data.manage");
  const byPlatform = new Map(connectors.map((c) => [c.platform, c]));
  // The brand's paid campaigns, to say on each ad account what disconnecting it means.
  const adCampaigns = accounts.some((a) => byPlatform.get(a.platform)?.ads)
    ? await client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns", {
          params: { path: { org_id: org, brand_id: brand }, query: { limit: 200 } },
        })
        .then((r) => r.data ?? [])
    : [];
  const sourceById = new Map(sources.map((s) => [s.id, s]));
  const connectable = directlyConnectable(connectors);
  const now = new Date();
  // The platform has no numbers for days still to come.
  const today = todayIn(zone);
  const offers = connectOffers(connectors);
  const connectedCount = new Map<string, number>();
  for (const a of accounts) {
    if (a.status === "connected") connectedCount.set(a.platform, (connectedCount.get(a.platform) ?? 0) + 1);
  }
  const others = connectors.filter((c) => !c.sign_in && !c.token_sign_in);

  return (
    <>
      <PageHeader
        title="Connected accounts"
        description={`${
          canManage
            ? "Press Connect, sign in on the platform's own page and pick your account. That's all."
            : `The accounts your AI team reads and posts through. ${whoConnects} connect them.`
        } Only a person connects or disconnects one, and it is kept in the activity history. Practice accounts are badged and never mixed with real numbers.`}
      />
      {canManage && offers.length ? (
        <section aria-labelledby="add-account" className="mb-8 flex flex-col gap-3">
          <h2 id="add-account" className="text-lg font-semibold">
            Add an account
          </h2>
          <ConnectTiles org={org} brand={brand} connectors={connectors} connected={connectedCount} />
        </section>
      ) : null}
      {accounts.length ? <h2 className="mb-3 text-lg font-semibold">Your accounts</h2> : null}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="flex flex-col gap-3">
          {accounts.length === 0 ? (
            <Card>
              <EmptyState icon={Plug} title="No accounts connected">
                {canManage
                  ? "Connect one above, and your AI team can read its numbers and, only with your permission, post to it."
                  : `${whoConnects} connect them. Then your AI team can read their numbers and, only with your permission, post to them.`}
              </EmptyState>
            </Card>
          ) : null}
          {accounts.map((a) => {
            const platform = byPlatform.get(a.platform);
            const resources = platform?.sync_resources ?? [];
            // Accounts reached with a sign-in sync on a schedule in the worker, never from here.
            const signedIn = Boolean(platform?.sign_in);
            const source = a.data_source_id ? sourceById.get(a.data_source_id) : undefined;
            const freshness = source ? freshnessOf(source.freshness) : undefined;
            const onIt = platform?.ads ? accountCampaignsNote(a, adCampaigns) : null;
            const window = syncWindow(resources, now, today);
            return (
              <Card key={a.id} role="region" className="flex flex-col gap-3" aria-label={`${a.display_name} account`}>
                <div className="flex flex-wrap items-center gap-2">
                  <ChannelTile channel={platformLogo(a.platform)} size={28} />
                  <h3 className="font-medium">{a.display_name}</h3>
                  <Badge tone={statusTone(a.status)}>{statusLabel(a.status)}</Badge>
                  {a.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                  {a.status === "connected" && freshness ? (
                    <Badge tone={FRESHNESS_TONE[freshness]}>{FRESHNESS_LABEL[freshness]}</Badge>
                  ) : null}
                </div>
                <p className="text-[13px] text-fg-muted">{platformLabel(a.platform)}</p>
                {onIt ? (
                  <div data-testid="account-campaigns">
                    <InlineAlert tone={onIt.tone} title={onIt.text} />
                  </div>
                ) : null}
                <dl className="grid gap-x-4 gap-y-1 text-[13px] sm:grid-cols-[9rem_1fr]">
                  {source ? (
                    <>
                      <dt className="text-fg-muted">Numbers</dt>
                      <dd>{freshnessDetail(source, when)}</dd>
                    </>
                  ) : null}
                  {lastProblem(a) ? (
                    <>
                      <dt className="text-fg-muted">Last problem</dt>
                      <dd>{lastProblem(a)}</dd>
                    </>
                  ) : null}
                </dl>
                <Disclosure>
                  <dl className="grid gap-x-4 gap-y-1 text-[13px] sm:grid-cols-[9rem_1fr]">
                    <dt className="text-fg-muted">Platform</dt>
                    <dd>{platformLabel(a.platform)}</dd>
                    <dt className="text-fg-muted">Account ID</dt>
                    <dd className="break-all">{a.account_ref}</dd>
                    <dt className="text-fg-muted">Channel</dt>
                    <dd>{channelName(a.channel)}</dd>
                    <dt className="text-fg-muted">Connected</dt>
                    <dd>{when(a.connected_at)}</dd>
                    {a.revoked_at ? (
                      <>
                        <dt className="text-fg-muted">Disconnected</dt>
                        <dd>{when(a.revoked_at)}</dd>
                      </>
                    ) : null}
                  </dl>
                </Disclosure>
                {a.status === "connected" && signedIn ? (
                  <p className="text-[13px] text-fg-muted">Numbers are read automatically every few hours.</p>
                ) : null}
                {canSync && a.status === "connected" && !signedIn && resources.length > 0 && a.data_source_id ? (
                  <details>
                    <summary className="cursor-pointer text-[13px] font-medium text-accent">Sync numbers</summary>
                    <p className="mt-2 text-[13px] text-fg-muted">Read this account&apos;s numbers for the days you choose.</p>
                    <div className="mt-3">
                      <ActionForm action={syncAccount.bind(null, org, brand, a.id, zone)} submitLabel="Sync now" variant="secondary">
                        <div className="grid gap-3 sm:grid-cols-3">
                          <Field id={`resource-${a.id}`} label="Data">
                            <Select id={`resource-${a.id}`} name="resource" defaultValue={resources[0]}>
                              {resources.map((r) => (
                                <option key={r} value={r}>
                                  {resourceName(r)}
                                </option>
                              ))}
                            </Select>
                          </Field>
                          <Field id={`from-${a.id}`} label="From">
                            <Input id={`from-${a.id}`} name="window_start" type="date" defaultValue={window.start} max={today} required />
                          </Field>
                          <Field id={`to-${a.id}`} label="To">
                            <Input id={`to-${a.id}`} name="window_end" type="date" defaultValue={window.end} max={today} required />
                          </Field>
                        </div>
                      </ActionForm>
                    </div>
                  </details>
                ) : null}
                {canManage ? (
                <div className="flex flex-wrap gap-3">
                  {a.status !== "connected" && platform?.sign_in && platform.connectable ? (
                    <ActionForm
                      action={startSignIn.bind(null, org, brand, a.platform)}
                      submitLabel={`Sign in again with ${providerLabel(platform.sign_in)}`}
                      pendingLabel="Opening sign-in…"
                      variant="secondary"
                      className="flex flex-col gap-2"
                    />
                  ) : null}
                  {a.status !== "connected" && platform && directlyConnectable([platform]).length > 0 ? (
                    <ActionForm
                      action={connectAccount.bind(null, org, brand)}
                      submitLabel="Reconnect"
                      variant="secondary"
                      className="flex flex-col gap-2"
                    >
                      <input type="hidden" name="platform" value={a.platform} />
                      <input type="hidden" name="display_name" value={a.display_name} />
                      <input type="hidden" name="account_ref" value={a.account_ref} />
                    </ActionForm>
                  ) : null}
                  {a.status !== "revoked" ? (
                    <ConfirmAction
                      action={revokeAccount.bind(null, org, brand, a.id)}
                      label="Disconnect"
                      question={disconnectQuestion(a.display_name, platform?.sign_in ? providerLabel(platform.sign_in) : null)}
                      confirmLabel="Yes, disconnect"
                      pendingLabel="Disconnecting…"
                    />
                  ) : null}
                </div>
                ) : null}
              </Card>
            );
          })}
        </div>
        <div className="flex flex-col gap-6">
          {!canManage && accounts.length ? (
            <p className="text-[13px] text-fg-muted">{whoConnects} connect and disconnect accounts.</p>
          ) : null}
          {canManage ? (
          <Card>
            <h2 className="mb-1 font-medium">Connect an account by its ID</h2>
            <p className="mb-4 text-[13px] text-fg-muted">
              For email sending and practice accounts.{" "}
              <Term
                term="Simulated platform"
                explanation="A practice account that makes demo numbers, so you can try things safely."
              >
                Simulated
              </Term>{" "}
              ones make demo numbers only.
            </p>
            {connectable.length === 0 ? (
              <p className="text-sm text-fg-muted">No platform can be connected this way yet.</p>
            ) : (
              <ActionForm action={connectAccount.bind(null, org, brand)} submitLabel="Connect" resetOnSuccess>
                <ConnectByIdFields
                  options={connectable.map((c) => ({ platform: c.platform, label: platformLabel(c.platform), hint: accountIdHint(c) }))}
                />
              </ActionForm>
            )}
          </Card>
          ) : null}
          {others.length ? (
            <Card>
              <Disclosure label="What each platform reads" openLabel="Hide the platform list">
                <ul className="flex flex-col gap-3 text-sm">
                  {others.map((c) => (
                    <li key={c.platform} className="flex flex-col gap-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium">{platformLabel(c.platform)}</span>
                        {c.simulated ? <Badge tone="warning">Simulated</Badge> : null}
                      </div>
                      <p className="text-[13px] text-fg-muted">
                        {readsLine(c)}
                        {c.unavailable_markets.length ? ` · not available in ${c.unavailable_markets.join(", ")}` : ""}
                      </p>
                    </li>
                  ))}
                </ul>
              </Disclosure>
            </Card>
          ) : null}
        </div>
      </div>
    </>
  );
}
