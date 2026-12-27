import { Badge, Card, Disclosure, EmptyState, Field, InlineAlert, Input, PageHeader, Select } from "@mos/ui";
import { CirclePause } from "lucide-react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { api, data, ownRoles } from "@/lib/api";
import { departmentName } from "@/lib/names";
import { CHANNEL_PATTERN, forBrand, mayLift, pauseBadge, pauseMessage, scopeLabel } from "@/lib/pauses";

import { activatePause, releasePause } from "./actions";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";
import { can, myBrands, rightsIn, roleIn, whoCan } from "@/lib/roles";


export default async function PauseSwitches({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ done?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const done = pauseMessage((await searchParams).done);
  const base = `/o/${org}/b/${brand}/pauses`;
  const client = await api(base);
  const orgPath = { params: { path: { org_id: org } } };
  const [me, view, brands, members, actionTypes, deletion] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/governance/pauses", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/brands", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/members", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/governance/action-types", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/deletion", orgPath).then((r) => data(r, base)),
  ]);
  const rights = rightsIn(me, org);
  const canPause = can(rights, "governance.manage");
  // Someone limited to some brands lifts only those brands' own pauses (t5-05).
  const mine = myBrands(me, org);
  const brandName = (id: string) => brands.find((b) => b.id === id)?.name;
  const person = (id: string) => {
    const m = members.find((x) => x.user_id === id);
    return m ? (m.name ?? m.email) : "A former member";
  };
  const departments = [...new Set(actionTypes.flatMap((a) => a.departments))].sort();
  const here = brandName(brand) ?? "this brand";
  const covering = forBrand(view.pauses, brand);
  const elsewhere = view.pauses.filter((p) => !covering.includes(p));
  // A scope already paused is not offered again; the list above shows its pause.
  const orgPaused = covering.some((p) => p.scope_type === "org");
  const brandPaused = covering.some((p) => p.scope_type === "brand" && p.brand_id === brand);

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
          Also pause the ad campaigns running under it on the ad platforms. Lifting the pause later does not turn
          them back on.
        </span>
      </label>
    </>
  );

  return (
    <>
      <PageHeader
        title="Pause"
        description="Stop anything new from going out: posts, replies, messages, ads and budget changes, whoever asks. Work under way stops at its next step. Lifting a pause needs your sign-in code."
      />
      <div className="flex max-w-4xl flex-col gap-4">
        {view.global_pause ? (
          <InlineAlert tone="danger" title="The platform operator has paused every organization.">
            Nothing new starts until they resume it. This is not one of your settings.
          </InlineAlert>
        ) : null}
        {done ? <InlineAlert tone="success" title={done} /> : null}
        <p className="text-[0.8125rem] text-fg-muted">
          In an emergency anyone in the team can stop everything from the{" "}
          <Link className="text-accent hover:underline" href={`/o/${org}/stop`}>
            emergency stop
          </Link>{" "}
          page, after confirming it&apos;s them. Bookmark it.
        </p>
        <Card role="region" aria-label="Active pauses" className="flex flex-col gap-3">
          <h2 className="font-medium">Active pauses</h2>
          {view.pauses.length === 0 ? (
            <EmptyState icon={CirclePause} title="Nothing is paused">
              Your AI team is working, inside its permissions and your rules.
            </EmptyState>
          ) : (
            <ul className="flex flex-col divide-y divide-border">
              {[...covering, ...elsewhere].map((p) => {
                const label = scopeLabel(p, brandName);
                const badge = pauseBadge(p, brand);
                // A scheduled deletion keeps the whole organization paused; the API refuses to lift it.
                const heldByDeletion = deletion !== null && p.scope_type === "org";
                return (
                  <li key={p.id} aria-label={label} className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{label}</span>
                      <Badge tone={badge.tone}>{badge.label}</Badge>
                    </div>
                    <dl className="grid gap-x-4 gap-y-1 text-[0.8125rem] sm:grid-cols-[8rem_1fr]">
                      <dt className="text-fg-muted">Reason</dt>
                      <dd>{p.reason}</dd>
                      <dt className="text-fg-muted">Paused by</dt>
                      <dd>
                        {person(p.activated_by)}, {when(p.activated_at)}
                      </dd>
                      <dt className="text-fg-muted">Ad campaigns</dt>
                      <dd>{p.pause_platform ? "Also paused on the ad platforms" : "Not paused on the ad platforms"}</dd>
                    </dl>
                    {heldByDeletion ? (
                      <p className="text-[0.8125rem] text-fg-muted">
                        This organization is set to be deleted, so this pause ends only when the deletion is cancelled.
                        Your Super Admin can cancel it on Export &amp; delete.
                      </p>
                    ) : canPause && !mayLift(p, mine) ? (
                      <p className="text-[0.8125rem] text-fg-muted">
                        This pause covers every brand, so someone who works on every brand lifts it.
                      </p>
                    ) : canPause ? (
                      <ActionForm
                        action={releasePause.bind(null, org, brand, p.id)}
                        submitLabel="Lift this pause"
                        resumeKey={p.id}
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
          <>
            <div className="grid gap-4 md:grid-cols-2">
              <Card role="region" aria-label="Pause this brand" className="flex flex-col gap-3">
                <h2 className="font-medium">Pause {here}</h2>
                <p className="text-[0.8125rem] text-fg-muted">Everything for this brand stops; other brands carry on.</p>
                {brandPaused ? (
                  <p className="text-[0.8125rem] font-medium">Already paused. Lift it under Active pauses.</p>
                ) : (
                  <ActionForm action={activatePause.bind(null, org, brand, "brand")} submitLabel="Pause brand" variant="danger">
                    {reasonField("brand-reason")}
                  </ActionForm>
                )}
              </Card>
              <Card role="region" aria-label="Pause the organization" className="flex flex-col gap-3">
                <h2 className="font-medium">Pause the whole organization</h2>
                <p className="text-[0.8125rem] text-fg-muted">Every brand, department and channel stops at once.</p>
                {orgPaused ? (
                  <p className="text-[0.8125rem] font-medium">
                    {mine === null ? "Already paused. Lift it under Active pauses." : "Already paused."}
                  </p>
                ) : (
                  <ActionForm action={activatePause.bind(null, org, brand, "org")} submitLabel="Pause organization" variant="danger">
                    {reasonField("org-reason")}
                  </ActionForm>
                )}
              </Card>
            </div>
            <Disclosure label="Pause only part of the work" openLabel="Hide the finer pauses">
              <div className="grid gap-4 md:grid-cols-2">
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
                            {departmentName(d)}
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
                    <Field id="channel" label="Channel" hint="As named on Connected accounts, for example instagram.">
                      <Input id="channel" name="scope_key" pattern={CHANNEL_PATTERN} maxLength={64} required />
                    </Field>
                    {whereField("channel-where")}
                    {reasonField("channel-reason")}
                  </ActionForm>
                </Card>
              </div>
            </Disclosure>
          </>
        ) : (
          <p className="text-[0.8125rem] text-fg-muted">
            {whoCan("governance.manage", { roles: await ownRoles(client, org), reader: roleIn(me, org) })} pause or lift
            a pause here. Anyone can use the emergency stop.
          </p>
        )}
      </div>
    </>
  );
}
