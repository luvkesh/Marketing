import { Card, Field, InlineAlert, Input } from "@mos/ui";
import type { Metadata } from "next";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { PAUSING_ROLES } from "@/lib/pauses";
import { dateTime } from "@/lib/when";

import { stopEverything } from "./actions";

export const metadata: Metadata = { title: "Emergency stop" };


/**
 * Break-glass (SECURITY_AND_GOVERNANCE.md §2): one page any member can bookmark, outside the
 * brand pages, that pauses the whole organization after a second-factor check.
 */
export default async function EmergencyStop({
  params,
  searchParams,
}: {
  params: Promise<{ org: string }>;
  searchParams: Promise<{ stopped?: string; reason?: string | string[] }>;
}) {
  const { org } = await params;
  const query = await searchParams;
  const stopped = query.stopped === "1";
  // The reason typed before confirming it's them comes back in the address (keepOnStepUp).
  const typed = (Array.isArray(query.reason) ? query.reason[0] : query.reason)?.slice(0, 500) ?? "";
  const path = `/o/${org}/stop`;
  const client = await api(path);
  const orgPath = { params: { path: { org_id: org } } };
  const [me, organization, view, brands] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, path)),
    client.GET("/api/v1/orgs/{org_id}", orgPath).then((r) => data(r, path)),
    client.GET("/api/v1/orgs/{org_id}/governance/pauses", orgPath).then((r) => data(r, path)),
    client.GET("/api/v1/orgs/{org_id}/brands", orgPath).then((r) => data(r, path)),
  ]);
  // The organization has no time zone of its own: its first brand's, as on the Pause page.
  const zone = brands[0]?.timezone ?? "Asia/Kolkata";
  const when = (iso: string) => dateTime(iso, zone);
  const whole = view.pauses.find((p) => p.scope_type === "org");
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  // Lifting happens on a brand's Pause page; any brand's shows the organization's pauses.
  const pausePage = PAUSING_ROLES.includes(role) && brands[0] ? `/o/${org}/b/${brands[0].id}/pauses` : null;
  const openPause = pausePage ? (
    <Link className="font-medium text-accent hover:underline" href={pausePage}>
      Open Pause
    </Link>
  ) : null;

  return (
    <main className="mx-auto flex min-h-screen max-w-xl flex-col gap-6 px-6 py-12">
      <div>
        <p className="text-[13px] text-fg-muted">{organization.name}</p>
        <h1 className="text-2xl font-semibold">Emergency stop</h1>
        <p className="mt-2 text-sm text-fg-muted">
          Stops everything in {organization.name}: neither the AI nor a person can start anything new that reaches the
          outside world (posts, replies, messages, ads, budget changes) until your Super Admin or an admin lifts the pause. Anyone
          in the team can use this. You confirm it&apos;s you with your sign-in code, and the stop is kept in the
          activity history.
        </p>
      </div>
      {stopped ? (
        <InlineAlert tone="success" title={`Everything in ${organization.name} is paused.`}>
          Your Super Admin or an admin lifts it on the Pause page once it is safe. {openPause}
        </InlineAlert>
      ) : null}
      {whole ? (
        <Card role="region" aria-label="Organization paused" className="flex flex-col gap-1 text-sm">
          <p className="font-medium">The whole organization is paused.</p>
          <p className="text-fg-muted">
            Since {when(whole.activated_at)}: {whole.reason}
          </p>
          {openPause && !stopped ? <p>{openPause} to lift it once it is safe.</p> : null}
        </Card>
      ) : (
        <Card role="region" aria-label="Stop everything" className="flex flex-col gap-3">
          <ActionForm action={stopEverything.bind(null, org)} submitLabel="Stop everything" variant="danger" keepOnStepUp={["reason"]}>
            <Field id="stop-reason" label="What is going wrong?" hint="A few words, so the team knows why everything stopped.">
              <Input id="stop-reason" name="reason" minLength={3} maxLength={500} required defaultValue={typed} />
            </Field>
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" name="pause_platform" className="mt-1" />
              <span>Also pause every running ad campaign on the ad platforms.</span>
            </label>
          </ActionForm>
        </Card>
      )}
      <Link className="text-sm text-fg-muted underline" href={`/o/${org}`}>
        Back to {organization.name}
      </Link>
    </main>
  );
}
