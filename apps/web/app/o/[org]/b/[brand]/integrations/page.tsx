import {
  Badge,
  Card,
  Disclosure,
  EmptyState,
  Field,
  Input,
  PageHeader,
  Select,
  Term,
} from "@mos/ui";
import { Plug } from "lucide-react";

import { ActionForm } from "@/components/action-form";
import { ChannelTile } from "@/components/channel-logo";
import { can, roleIn } from "@/lib/roles";
import { api, data } from "@/lib/api";
import {
  FRESHNESS_LABEL,
  FRESHNESS_TONE,
  freshnessDetail,
  freshnessOf,
} from "@/lib/freshness";
import {
  directlyConnectable,
  platformBrand,
  platformLabel,
  providerLabel,
  statusLabel,
  statusTone,
  tokenConnectable,
} from "@/lib/integrations";
import { defaultWindow } from "@/lib/periods";

import {
  connectAccount,
  connectWithToken,
  revokeAccount,
  startSignIn,
  syncAccount,
} from "./actions";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";

export default async function Integrations({
  params,
}: {
  params: Promise<{ org: string; brand: string }>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const client = await api(`/o/${org}/b/${brand}/integrations`);
  const path = { params: { path: { org_id: org, brand_id: brand } } };
  const [connectors, accounts, sources, me] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/connectors", {
        params: { path: { org_id: org } },
      })
      .then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", path)
      .then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/sources", path)
      .then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  // Connecting and syncing are for the roles that may: others read the page only.
  const role = roleIn(me, org);
  const canManage = can(role, "integrations.manage");
  const canSync = can(role, "data.manage");
  const byPlatform = new Map(connectors.map((c) => [c.platform, c]));
  const sourceById = new Map(sources.map((s) => [s.id, s]));
  const connectable = directlyConnectable(connectors);
  const window = defaultWindow(new Date());
  const withSignIn = connectors.filter((c) => c.sign_in);
  const withToken = tokenConnectable(connectors);
  const others = connectors.filter((c) => !c.sign_in && !c.token_sign_in);

  return (
    <>
      <PageHeader
        title="Connected accounts"
        description="The accounts you post from and read numbers from. Only a person connects or disconnects one, and it is kept in the activity history. Demo accounts are badged and never mixed with real numbers."
      />
      <div className="grid gap-6 xl:grid-cols-[1fr_22rem]">
        <div className="flex flex-col gap-3">
          {accounts.length === 0 ? (
            <Card>
              <EmptyState icon={Plug} title="No accounts connected">
                Connect an account, and your AI team can read its numbers and,
                only with your permission, post to it.
              </EmptyState>
            </Card>
          ) : null}
          {accounts.map((a) => {
            const platform = byPlatform.get(a.platform);
            const resources = platform?.sync_resources ?? [];
            // Accounts reached with a sign-in sync on a schedule in the worker, never from here.
            const signedIn = Boolean(platform?.sign_in);
            const source = a.data_source_id
              ? sourceById.get(a.data_source_id)
              : undefined;
            const freshness = source
              ? freshnessOf(source.freshness)
              : undefined;
            return (
              <Card
                key={a.id}
                role="region"
                className="flex flex-col gap-3"
                aria-label={`${a.display_name} account`}
              >
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="font-medium">{a.display_name}</h2>
                  <Badge tone={statusTone(a.status)}>
                    {statusLabel(a.status)}
                  </Badge>
                  {a.data_realm === "demo" ? (
                    <Badge tone="warning">Demo data</Badge>
                  ) : null}
                  {a.status === "connected" && freshness ? (
                    <Badge tone={FRESHNESS_TONE[freshness]}>
                      {FRESHNESS_LABEL[freshness]}
                    </Badge>
                  ) : null}
                </div>
                <p className="text-[13px] text-fg-muted">
                  {platformLabel(a.platform)}
                </p>
                <dl className="grid gap-x-4 gap-y-1 text-[13px] sm:grid-cols-[9rem_1fr]">
                  {source ? (
                    <>
                      <dt className="text-fg-muted">Numbers</dt>
                      <dd>{freshnessDetail(source, when)}</dd>
                    </>
                  ) : null}
                  {a.last_error ? (
                    <>
                      <dt className="text-fg-muted">Last problem</dt>
                      <dd>{a.last_error}</dd>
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
                    <dd>{a.channel}</dd>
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
                  <p className="text-[13px] text-fg-muted">
                    Numbers are read automatically every few hours.
                  </p>
                ) : null}
                {canSync &&
                a.status === "connected" &&
                !signedIn &&
                resources.length > 0 &&
                a.data_source_id ? (
                  <details>
                    <summary className="cursor-pointer text-[13px] font-medium text-accent">
                      Sync numbers
                    </summary>
                    <p className="mt-2 text-[13px] text-fg-muted">
                      Read this account&apos;s numbers for the days you choose.
                    </p>
                    <div className="mt-3">
                      <ActionForm
                        action={syncAccount.bind(null, org, brand, a.id)}
                        submitLabel="Sync now"
                        variant="secondary"
                      >
                        <div className="grid gap-3 sm:grid-cols-3">
                          <Field id={`resource-${a.id}`} label="Data">
                            <Select
                              id={`resource-${a.id}`}
                              name="resource"
                              defaultValue={resources[0]}
                            >
                              {resources.map((r) => (
                                <option key={r} value={r}>
                                  {r.replaceAll("_", " ")}
                                </option>
                              ))}
                            </Select>
                          </Field>
                          <Field id={`from-${a.id}`} label="From">
                            <Input
                              id={`from-${a.id}`}
                              name="window_start"
                              type="date"
                              defaultValue={window.start}
                              required
                            />
                          </Field>
                          <Field id={`to-${a.id}`} label="To">
                            <Input
                              id={`to-${a.id}`}
                              name="window_end"
                              type="date"
                              defaultValue={window.end}
                              required
                            />
                          </Field>
                        </div>
                      </ActionForm>
                    </div>
                  </details>
                ) : null}
                {canManage ? (
                  <div className="flex flex-wrap gap-3">
                    {a.status !== "connected" &&
                    platform?.sign_in &&
                    platform.connectable ? (
                      <ActionForm
                        action={startSignIn.bind(null, org, brand, a.platform)}
                        submitLabel={`Sign in again with ${providerLabel(platform.sign_in)}`}
                        pendingLabel="Opening sign-in…"
                        variant="secondary"
                        className="flex flex-col gap-2"
                      />
                    ) : null}
                    {a.status !== "connected" &&
                    platform &&
                    directlyConnectable([platform]).length > 0 ? (
                      <ActionForm
                        action={connectAccount.bind(null, org, brand)}
                        submitLabel="Reconnect"
                        variant="secondary"
                        className="flex flex-col gap-2"
                      >
                        <input
                          type="hidden"
                          name="platform"
                          value={a.platform}
                        />
                        <input
                          type="hidden"
                          name="display_name"
                          value={a.display_name}
                        />
                        <input
                          type="hidden"
                          name="account_ref"
                          value={a.account_ref}
                        />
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
                ) : null}
              </Card>
            );
          })}
        </div>
        <div className="flex flex-col gap-6">
          {!canManage ? (
            <p className="text-[13px] text-fg-muted">
              Owners and admins connect and disconnect accounts.
            </p>
          ) : null}
          {canManage && withSignIn.length ? (
            <Card role="region" aria-label="Sign in to connect">
              <h2 className="mb-1 font-medium">Sign in to connect</h2>
              <p className="mb-3 text-[13px] text-fg-muted">
                You sign in on the platform&apos;s own page, then choose which
                accounts to connect.
              </p>
              <ul className="flex flex-col gap-3 text-sm">
                {withSignIn.map((c) => (
                  <li key={c.platform} className="flex flex-col gap-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <ChannelTile
                        channel={platformBrand(c.platform)}
                        size={24}
                      />
                      <span className="font-medium">
                        {platformLabel(c.platform)}
                      </span>
                      {c.sign_in && !c.connectable ? (
                        <Badge>Sign-in not set up</Badge>
                      ) : null}
                    </div>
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
                        Whoever runs this app needs to set up{" "}
                        {providerLabel(c.sign_in)} sign-in first.
                      </p>
                    ) : null}
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
          {canManage && withToken.length ? (
            <Card role="region" aria-label="Paste a token to connect">
              <h2 className="mb-1 font-medium">Paste a token to connect</h2>
              <p className="mb-3 text-[13px] text-fg-muted">
                You make the token in the platform&apos;s own settings. It is
                checked with the platform, then locked away: nobody can see it
                again, and your AI team never gets it.
              </p>
              <ul className="flex flex-col gap-4 text-sm">
                {withToken.map((c) => {
                  const spec = c.token_sign_in!;
                  return (
                    <li key={c.platform} className="flex flex-col gap-1">
                      <div className="flex items-center gap-2">
                        <ChannelTile
                          channel={platformBrand(c.platform)}
                          size={24}
                        />
                        <span className="font-medium">
                          {platformLabel(c.platform)}
                        </span>
                      </div>
                      <a
                        href={spec.how_to}
                        target="_blank"
                        rel="noreferrer"
                        className="text-[13px] text-accent underline-offset-2 hover:underline"
                      >
                        How to make it, on {platformLabel(c.platform)}&apos;s
                        help pages
                      </a>
                      <ActionForm
                        action={connectWithToken.bind(
                          null,
                          org,
                          brand,
                          c.platform,
                          spec.fields.map((f) => f.key),
                        )}
                        submitLabel={`Connect ${platformLabel(c.platform)}`}
                        pendingLabel="Checking with the platform…"
                        variant="secondary"
                        resetOnSuccess
                        className="mt-1 flex flex-col gap-2"
                      >
                        {spec.fields.map((f) => (
                          <Field
                            key={f.key}
                            id={`${c.platform}-${f.key}`}
                            label={f.label}
                            hint={f.help}
                          >
                            <Input
                              id={`${c.platform}-${f.key}`}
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
                    </li>
                  );
                })}
              </ul>
            </Card>
          ) : null}
          {canManage ? (
            <Card>
              <h2 className="mb-1 font-medium">Connect an account by its ID</h2>
              <p className="mb-4 text-[13px] text-fg-muted">
                For platforms without a sign-in here.{" "}
                <Term
                  term="Simulated platform"
                  explanation="A practice account that makes demo numbers, so you can try things safely."
                >
                  Simulated
                </Term>{" "}
                ones make demo numbers only.
              </p>
              {connectable.length === 0 ? (
                <p className="text-sm text-fg-muted">
                  No platform can be connected this way yet.
                </p>
              ) : (
                <ActionForm
                  action={connectAccount.bind(null, org, brand)}
                  submitLabel="Connect"
                  resetOnSuccess
                >
                  <Field id="platform" label="Platform">
                    <Select
                      id="platform"
                      name="platform"
                      defaultValue={connectable[0]!.platform}
                    >
                      {connectable.map((c) => (
                        <option key={c.platform} value={c.platform}>
                          {platformLabel(c.platform)}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field
                    id="display_name"
                    label="Display name"
                    hint="What you call it here, for example Main Instagram."
                  >
                    <Input
                      id="display_name"
                      name="display_name"
                      required
                      maxLength={200}
                    />
                  </Field>
                  <Field
                    id="account_ref"
                    label="Account ID"
                    hint="The platform's own ID for the page or account. For Amazon SES: region:sending domain:configuration set, for example ap-south-1:mail.example.com:marketing."
                  >
                    <Input
                      id="account_ref"
                      name="account_ref"
                      required
                      maxLength={200}
                      pattern="[A-Za-z0-9._:@\-]+"
                    />
                  </Field>
                </ActionForm>
              )}
            </Card>
          ) : null}
          {others.length ? (
            <Card>
              <Disclosure
                label="What each platform reads"
                openLabel="Hide the platform list"
              >
                <ul className="flex flex-col gap-3 text-sm">
                  {others.map((c) => (
                    <li key={c.platform} className="flex flex-col gap-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium">
                          {platformLabel(c.platform)}
                        </span>
                        {c.simulated ? (
                          <Badge tone="warning">Simulated</Badge>
                        ) : null}
                      </div>
                      <p className="text-[13px] text-fg-muted">
                        {c.channel} · {c.metrics.length} kinds of numbers
                        {c.unavailable_markets.length
                          ? ` · not available in ${c.unavailable_markets.join(", ")}`
                          : ""}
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
