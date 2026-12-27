import { Badge, Card, EmptyState, InlineAlert, PageHeader } from "@mos/ui";
import { notFound } from "next/navigation";

import { BackLink } from "@/components/back-link";
import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { compareWithCurrent, conditionLabel, EFFECTS, MODES, restoreSummary, RULE_CHANGE, scopeLabel } from "@/lib/policies";

import { restoreVersion } from "../../actions";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";


/** One saved version of the policy rules, compared with the current version, with a way to restore it. */
export default async function PolicyVersion({ params }: { params: Promise<{ org: string; brand: string; version: string }> }) {
  const { org, brand, version: raw } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  if (!/^[1-9]\d{0,8}$/.test(raw)) notFound();
  const number = Number(raw);
  const base = `/o/${org}/b/${brand}/policies`;
  const here = `${base}/versions/${number}`;
  const client = await api(here);
  const orgPath = { params: { path: { org_id: org } } };
  const [shown, view, brands, members] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/governance/policies/{version}", { params: { path: { org_id: org, version: number } } })
      .then((r) => data(r, here)),
    client.GET("/api/v1/orgs/{org_id}/governance/policies", orgPath).then((r) => data(r, here)),
    client.GET("/api/v1/orgs/{org_id}/brands", orgPath).then((r) => data(r, here)),
    client.GET("/api/v1/orgs/{org_id}/members", orgPath).then((r) => data(r, here)),
  ]);
  const brandName = (id: string) => brands.find((b) => b.id === id)?.name;
  const person = (id: string) => {
    const m = members.find((x) => x.user_id === id);
    return m ? (m.name ?? m.email) : "A former member";
  };
  const current = view.current;
  const isCurrent = current?.version === shown.version;
  const comparison = compareWithCurrent(shown.rules, current?.rules ?? []);

  return (
    <>
      <PageHeader
        title={`Rules, version ${shown.version}`}
        description={`Saved ${when(shown.created_at)} by ${person(shown.created_by)}${shown.note ? `: ${shown.note}` : "."}`}
      />
      <p className="mb-4 text-sm">
        <BackLink className="font-medium underline" href={base}>
          All rules
        </BackLink>
      </p>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_26rem]">
        <Card role="region" aria-label={`Rules in version ${shown.version}`} className="flex flex-col gap-3">
          <h2 className="font-medium">Rules in version {shown.version}</h2>
          {shown.rules.length === 0 ? (
            <EmptyState title="This version has no rules" />
          ) : (
            <ul className="flex flex-col gap-3">
              {comparison.rules.map(({ rule: r, change }) => (
                <li key={r.id} aria-label={r.description} className="flex flex-col gap-2 rounded-md border border-border p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{r.description}</span>
                    <Badge tone={r.mode === "dry_run" ? "warning" : "success"}>{MODES[r.mode].label}</Badge>
                    <Badge tone={r.effect === "deny" ? "danger" : "neutral"}>{EFFECTS[r.effect]}</Badge>
                    {isCurrent ? null : <Badge tone={RULE_CHANGE[change].tone}>{RULE_CHANGE[change].label}</Badge>}
                  </div>
                  <dl className="grid gap-x-4 gap-y-1 text-[0.8125rem] sm:grid-cols-[6rem_1fr]">
                    <dt className="text-fg-muted">Checks</dt>
                    <dd>{conditionLabel(r.when)}</dd>
                    <dt className="text-fg-muted">Applies to</dt>
                    <dd>{scopeLabel(r.scope, brandName)}</dd>
                    <dt className="text-fg-muted">Named as</dt>
                    <dd className="font-mono text-[0.75rem]">rule:{r.id}</dd>
                  </dl>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <div className="flex flex-col gap-4">
          {isCurrent ? (
            <InlineAlert tone="info" title="This is the current version." />
          ) : (
            <Card role="region" aria-label="Compared with now" className="flex flex-col gap-3">
              <h2 className="font-medium">Compared with now</h2>
              <p className="text-sm">
                {current ? `The current version is ${current.version}. ` : ""}
                {restoreSummary(comparison)}
              </p>
              {comparison.added.length > 0 ? (
                <div className="flex flex-col gap-1">
                  <h3 className="text-sm font-medium">Added since</h3>
                  <ul className="list-disc pl-5 text-[0.8125rem]">
                    {comparison.added.map((r) => (
                      <li key={r.id}>{r.description}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {view.can_change ? (
                <ActionForm
                  action={restoreVersion.bind(null, org, brand, shown.version, current?.version ?? 0)}
                  submitLabel={`Restore version ${shown.version}`}
                  pendingLabel="Restoring…"
                  className="flex flex-col gap-2"
                >
                  <p className="text-[0.8125rem] text-fg-muted">
                    Saves these rules as a new version, for every brand; history is kept. You confirm it&apos;s you with your
                    sign-in code.
                  </p>
                </ActionForm>
              ) : (
                <p className="text-[0.8125rem] text-fg-muted">
                  Your Super Admin and admins with access to every brand can restore a version.
                </p>
              )}
            </Card>
          )}
        </div>
      </div>
    </>
  );
}
