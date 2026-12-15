import { Badge, Card, EmptyState, Field, InlineAlert, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { words } from "@/lib/autonomy";
import { CHANNEL_PATTERN, forBrand, pauseMessage, PAUSING_ROLES, scopeLabel } from "@/lib/pauses";

import { activatePause, releasePause } from "./actions";

const when = (iso: string) => new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" });

export default async function PauseSwitches({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ done?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const done = pauseMessage((await searchParams).done);
  const base = `/o/${org}/b/${brand}/pauses`;
  const client = await api(base);
  const orgPath = { params: { path: { org_id: org } } };
  const [me, view, brands, members, actionTypes] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/governance/pauses", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/brands", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/members", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/governance/action-types", orgPath).then((r) => data(r, base)),
  ]);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const canPause = PAUSING_ROLES.includes(role);
  const brandName = (id: string) => brands.find((b) => b.id === id)?.name;
  const person = (id: string) => {
    const m = members.find((x) => x.user_id === id);
    return m ? (m.name ?? m.email) : "A former member";
  };
  const departments = [...new Set(actionTypes.flatMap((a) => a.departments))].sort();
  const here = brandName(brand) ?? "this brand";
  const covering = forBrand(view.pauses, brand);
  const elsewhere = view.pauses.filter((p) => !covering.includes(p));

  const whereField = (id: string) => (
    <Field id={id} label="Where">
      <Select id={id} name="where" defaultValue="brand">
        <option value="brand">This brand ({here})</option>
        <option value="all">Every brand</option>
      </Select>
    </Field>
  );
  const reasonField = (id: string) => (
    <>
      <Field id={id} label="Reason">
        <Input id={id} name="reason" minLength={3} maxLength={500} required />
      </Field>
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" name="pause_platform" className="mt-1" />
        <span>
          Also pause the ad campaigns running under it on the ad platforms. Releasing the pause does not turn them
          back on.
        </span>
      </label>
    </>
  );

  return (
    <>
      <PageHeader
        title="Pause switches"
        description="A pause refuses every new external action in its scope at once: publishing, replies, messages, ads and budget changes, whether an agent or a person asks. Work in progress stops at its next step. Releasing a pause needs a recent sign-in with a second factor."
      />
      <div className="flex max-w-4xl flex-col gap-4">
        {view.global_pause ? (
          <InlineAlert tone="danger" title="The platform operator has paused every organization.">
            Nothing runs until they resume it. This is not a setting of your organization.
          </InlineAlert>
        ) : null}
        {done ? <InlineAlert tone="success" title={done} /> : null}
        <p className="text-[13px] text-fg-muted">
          In an emergency any member can pause the whole organization from the{" "}
          <Link className="underline" href={`/o/${org}/stop`}>
            emergency stop
          </Link>{" "}
          page, after confirming a second factor. Bookmark it.
        </p>
        <Card role="region" aria-label="Active pauses" className="flex flex-col gap-3">
          <h2 className="font-medium">Active pauses</h2>
          {view.pauses.length === 0 ? (
            <EmptyState title="Nothing is paused">Agents act within their autonomy levels and your policy rules.</EmptyState>
          ) : (
            <ul className="flex flex-col gap-3">
              {[...covering, ...elsewhere].map((p) => {
                const label = scopeLabel(p, brandName);
                return (
                  <li key={p.id} aria-label={label} className="flex flex-col gap-2 rounded-md border border-border p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{label}</span>
                      <Badge tone={covering.includes(p) ? "danger" : "neutral"}>
                        {covering.includes(p) ? "Stops this brand" : "Other brand"}
                      </Badge>
                    </div>
                    <dl className="grid gap-x-4 gap-y-1 text-[13px] sm:grid-cols-[8rem_1fr]">
                      <dt className="text-fg-muted">Reason</dt>
                      <dd>{p.reason}</dd>
                      <dt className="text-fg-muted">Paused by</dt>
                      <dd>
                        {person(p.activated_by)}, {when(p.activated_at)}
                      </dd>
                      <dt className="text-fg-muted">Ad campaigns</dt>
                      <dd>{p.pause_platform ? "Also paused on the ad platforms" : "Not paused on the ad platforms"}</dd>
                    </dl>
                    {canPause ? (
                      <ActionForm
                        action={releasePause.bind(null, org, brand, p.id)}
                        submitLabel="Release"
                        variant="secondary"
                        className="flex max-w-md flex-col gap-2"
                      >
                        <Field id={`release-${p.id}`} label="Note (optional)">
                          <Input id={`release-${p.id}`} name="reason" maxLength={500} />
                        </Field>
                      </ActionForm>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )}
        </Card>
        {canPause ? (
          <div className="grid gap-4 md:grid-cols-2">
            <Card role="region" aria-label="Pause the organization" className="flex flex-col gap-3">
              <h2 className="font-medium">Pause the whole organization</h2>
              <p className="text-[13px] text-fg-muted">Every brand, department and channel.</p>
              <ActionForm action={activatePause.bind(null, org, brand, "org")} submitLabel="Pause organization" variant="danger">
                {reasonField("org-reason")}
              </ActionForm>
            </Card>
            <Card role="region" aria-label="Pause this brand" className="flex flex-col gap-3">
              <h2 className="font-medium">Pause {here}</h2>
              <p className="text-[13px] text-fg-muted">Every department and channel of this brand.</p>
              <ActionForm action={activatePause.bind(null, org, brand, "brand")} submitLabel="Pause brand" variant="danger">
                {reasonField("brand-reason")}
              </ActionForm>
            </Card>
            <Card role="region" aria-label="Pause a department" className="flex flex-col gap-3">
              <h2 className="font-medium">Pause a department</h2>
              <ActionForm action={activatePause.bind(null, org, brand, "department")} submitLabel="Pause department">
                <Field id="department" label="Department">
                  <Select id="department" name="scope_key" required defaultValue="">
                    <option value="" disabled>
                      Choose…
                    </option>
                    {departments.map((d) => (
                      <option key={d} value={d}>
                        {words(d)}
                      </option>
                    ))}
                  </Select>
                </Field>
                {whereField("department-where")}
                {reasonField("department-reason")}
              </ActionForm>
            </Card>
            <Card role="region" aria-label="Pause a channel" className="flex flex-col gap-3">
              <h2 className="font-medium">Pause a channel</h2>
              <ActionForm action={activatePause.bind(null, org, brand, "channel")} submitLabel="Pause channel">
                <Field id="channel" label="Channel" hint="As the platform is named in integrations, for example instagram.">
                  <Input id="channel" name="scope_key" pattern={CHANNEL_PATTERN} maxLength={64} required />
                </Field>
                {whereField("channel-where")}
                {reasonField("channel-reason")}
              </ActionForm>
            </Card>
          </div>
        ) : (
          <p className="text-[13px] text-fg-muted">Only owners and admins can pause or release.</p>
        )}
      </div>
    </>
  );
}
