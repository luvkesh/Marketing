import { Badge, Card, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { FRESHNESS_LABEL, FRESHNESS_TONE, freshnessDetail, freshnessOf } from "@/lib/freshness";
import { directlyConnectable, platformLabel, providerLabel, statusTone } from "@/lib/integrations";
import { defaultWindow } from "@/lib/periods";

import { connectAccount, revokeAccount, startSignIn, syncAccount } from "./actions";

const when = (iso: string) => new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" });

export default async function Integrations({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const client = await api(`/o/${org}/b/${brand}/integrations`);
  const path = { params: { path: { org_id: org, brand_id: brand } } };
  const [connectors, accounts, sources] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/connectors", { params: { path: { org_id: org } } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/sources", path).then((r) => data(r)),
  ]);
  const byPlatform = new Map(connectors.map((c) => [c.platform, c]));
  const sourceById = new Map(sources.map((s) => [s.id, s]));
  const connectable = directlyConnectable(connectors);
  const window = defaultWindow(new Date());

  return (
    <>
      <PageHeader
        title="Connected accounts"
        description="Platform accounts this brand has connected. Connecting and disconnecting go through the Action Gateway, so a pause or a missing permission stops them and the decision is kept. Simulated accounts produce demo data, which is badged and never counted in live figures."
      />
      <div className="grid gap-6 xl:grid-cols-[1fr_22rem]">
        <div className="flex flex-col gap-3">
          {accounts.length === 0 ? (
            <Card>
              <EmptyState title="No accounts connected">Connect an account to start syncing its numbers.</EmptyState>
            </Card>
          ) : null}
          {accounts.map((a) => {
            const platform = byPlatform.get(a.platform);
            const resources = platform?.sync_resources ?? [];
            // Accounts reached with a sign-in sync on a schedule in the worker, never from here.
            const signedIn = Boolean(platform?.sign_in);
            const source = a.data_source_id ? sourceById.get(a.data_source_id) : undefined;
            const freshness = source ? freshnessOf(source.freshness) : undefined;
            return (
              <Card key={a.id} role="region" className="flex flex-col gap-3" aria-label={`${a.display_name} account`}>
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="font-medium">{a.display_name}</h2>
                  <Badge tone={statusTone(a.status)}>{a.status}</Badge>
                  {a.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                  {a.status === "connected" && freshness ? (
                    <Badge tone={FRESHNESS_TONE[freshness]}>{FRESHNESS_LABEL[freshness]}</Badge>
                  ) : null}
                </div>
                <dl className="grid gap-x-4 gap-y-1 text-[13px] sm:grid-cols-[9rem_1fr]">
                  <dt className="text-fg-muted">Platform</dt>
                  <dd>{platformLabel(a.platform)}</dd>
                  <dt className="text-fg-muted">Account</dt>
                  <dd className="break-all">{a.account_ref}</dd>
                  <dt className="text-fg-muted">Channel</dt>
                  <dd>{a.channel}</dd>
                  <dt className="text-fg-muted">Connected</dt>
                  <dd>{when(a.connected_at)}</dd>
                  {source ? (
                    <>
                      <dt className="text-fg-muted">Numbers</dt>
                      <dd>{freshnessDetail(source, when)}</dd>
                    </>
                  ) : null}
                  {a.revoked_at ? (
                    <>
                      <dt className="text-fg-muted">Disconnected</dt>
                      <dd>{when(a.revoked_at)}</dd>
                    </>
                  ) : null}
                  {a.last_error ? (
                    <>
                      <dt className="text-fg-muted">Last problem</dt>
                      <dd>{a.last_error}</dd>
                    </>
                  ) : null}
                </dl>
                {a.status === "connected" && signedIn ? (
                  <p className="text-[13px] text-fg-muted">Numbers are read automatically every few hours.</p>
                ) : null}
                {a.status === "connected" && !signedIn && resources.length > 0 && a.data_source_id ? (
                  <details>
                    <summary className="cursor-pointer text-[13px] text-accent">Sync numbers</summary>
                    <div className="mt-3">
                      <ActionForm action={syncAccount.bind(null, org, brand, a.id)} submitLabel="Sync now" variant="secondary">
                        <div className="grid gap-3 sm:grid-cols-3">
                          <Field id={`resource-${a.id}`} label="Data">
                            <Select id={`resource-${a.id}`} name="resource" defaultValue={resources[0]}>
                              {resources.map((r) => (
                                <option key={r} value={r}>
                                  {r.replaceAll("_", " ")}
                                </option>
                              ))}
                            </Select>
                          </Field>
                          <Field id={`from-${a.id}`} label="From">
                            <Input id={`from-${a.id}`} name="window_start" type="date" defaultValue={window.start} required />
                          </Field>
                          <Field id={`to-${a.id}`} label="To">
                            <Input id={`to-${a.id}`} name="window_end" type="date" defaultValue={window.end} required />
                          </Field>
                        </div>
                      </ActionForm>
                    </div>
                  </details>
                ) : null}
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
                    <ActionForm
                      action={revokeAccount.bind(null, org, brand, a.id)}
                      submitLabel="Disconnect"
                      variant="danger"
                      className="flex flex-col gap-2"
                    />
                  ) : null}
                </div>
              </Card>
            );
          })}
        </div>
        <div className="flex flex-col gap-6">
          <Card>
            <h2 className="mb-4 font-medium">Connect an account</h2>
            {connectable.length === 0 ? (
              <p className="text-sm text-fg-muted">No platform can be connected yet.</p>
            ) : (
              <ActionForm action={connectAccount.bind(null, org, brand)} submitLabel="Connect" resetOnSuccess>
                <Field id="platform" label="Platform" hint="Simulated platforms produce demo data only.">
                  <Select id="platform" name="platform" defaultValue={connectable[0]!.platform}>
                    {connectable.map((c) => (
                      <option key={c.platform} value={c.platform}>
                        {platformLabel(c.platform)}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id="display_name" label="Display name">
                  <Input id="display_name" name="display_name" required maxLength={200} />
                </Field>
                <Field
                  id="account_ref"
                  label="Account ID"
                  hint="The platform's ID for the page or account. For Amazon SES: region:sending domain:configuration set, for example ap-south-1:mail.example.com:marketing."
                >
                  <Input id="account_ref" name="account_ref" required maxLength={200} pattern="[A-Za-z0-9._:@\-]+" />
                </Field>
              </ActionForm>
            )}
          </Card>
          <Card>
            <h2 className="mb-3 font-medium">Available platforms</h2>
            <ul className="flex flex-col gap-3 text-sm">
              {connectors.map((c) => (
                <li key={c.platform} className="flex flex-col gap-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{platformLabel(c.platform)}</span>
                    {c.simulated ? <Badge tone="warning">Simulated</Badge> : null}
                    {c.sign_in && !c.connectable ? <Badge>Sign-in not set up</Badge> : null}
                  </div>
                  <p className="text-[13px] text-fg-muted">
                    {c.channel} · {c.metrics.length} metrics
                    {c.unavailable_markets.length ? ` · not available in ${c.unavailable_markets.join(", ")}` : ""}
                  </p>
                  {c.sign_in && c.connectable ? (
                    <ActionForm
                      action={startSignIn.bind(null, org, brand, c.platform)}
                      submitLabel={`Sign in with ${providerLabel(c.sign_in)}`}
                      pendingLabel="Opening sign-in…"
                      variant="secondary"
                      className="mt-1 flex flex-col gap-2"
                    />
                  ) : null}
                  {c.sign_in && !c.connectable ? (
                    <p className="text-[13px] text-fg-muted">
                      Connecting it needs the {providerLabel(c.sign_in)} OAuth client in the API settings.
                    </p>
                  ) : null}
                </li>
              ))}
            </ul>
          </Card>
        </div>
      </div>
    </>
  );
}
