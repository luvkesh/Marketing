import { Badge, Card, PageHeader, Textarea } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { BrandStyleCard } from "@/components/brand-style-card";
import { can, rightsIn } from "@/lib/roles";
import { api, data } from "@/lib/api";
import { human } from "@/lib/objectives";

import { confirmSection, decideProposal, saveStyle } from "./actions";

/** A section's words. One without plain text (an AI suggestion in parts) reads as one line per part. */
function body(content: Record<string, unknown>): string {
  if (typeof content.text === "string") return content.text;
  return Object.entries(content)
    .filter(([, v]) => v !== null && v !== undefined && v !== "")
    .map(([k, v]) => {
      const value = Array.isArray(v) ? v.map((x) => (typeof x === "string" ? x : JSON.stringify(x))).join(", ") : typeof v === "string" ? v : JSON.stringify(v);
      return `${human(k)}: ${value}`;
    })
    .join("\n");
}

export default async function Guidelines({
  params,
}: {
  params: Promise<{ org: string; brand: string }>;
}) {
  const { org, brand } = await params;
  const client = await api(`/o/${org}/b/${brand}/guidelines`);
  const path = { params: { path: { org_id: org, brand_id: brand } } };
  const [overview, style, me] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/guidelines", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/style", path).then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  const canWrite = can(rightsIn(me, org), "guidelines.write");
  const confirmed = new Map(overview.confirmed.map((g) => [g.section, g]));
  const sections = [...overview.confirmed.map((g) => g.section), ...overview.missing_sections].sort();
  const proposals = new Map<string, typeof overview.pending_proposals>();
  for (const p of overview.pending_proposals) proposals.set(p.section, [...(proposals.get(p.section) ?? []), p]);

  return (
    <>
      <PageHeader
        title="Brand guidelines"
        description={`${overview.confirmed.length} of ${sections.length} sections confirmed. The AI follows only confirmed sections; its suggestions wait for a person.`}
      />
      <div className="flex flex-col gap-4">
        <BrandStyleCard
          out={style}
          audiencesHref={`/o/${org}/b/${brand}/audiences`}
          canWrite={canWrite}
          action={saveStyle.bind(null, org, brand)}
        />
        {sections.map((section) => {
          const current = confirmed.get(section);
          return (
            <Card key={section}>
              <details>
                <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-x-3 gap-y-1">
                  <span className="font-medium">{human(section)}</span>
                  <span className="flex flex-wrap gap-1">
                    {proposals.get(section)?.length ? (
                      <Badge tone="warning">{proposals.get(section)?.length === 1 ? "1 AI suggestion" : `${proposals.get(section)?.length} AI suggestions`}</Badge>
                    ) : null}
                    {current ? <Badge tone="success">Confirmed, version {current.version}</Badge> : <Badge>Not written yet</Badge>}
                  </span>
                </summary>
                <div className="mt-4 flex flex-col gap-4">
                  {(proposals.get(section) ?? []).map((p) => (
                    <div key={p.id} className="rounded-md border border-warning/40 p-3">
                      <p className="mb-1 text-[0.8125rem] font-medium text-warning">AI suggestion (not confirmed yet)</p>
                      <pre className="whitespace-pre-wrap text-sm">{body(p.content)}</pre>
                      {p.rationale ? <p className="mt-2 text-[0.8125rem] text-fg-muted">Why: {p.rationale}</p> : null}
                      {canWrite ? (
                      <div className="mt-3 flex gap-2">
                        <ActionForm action={decideProposal.bind(null, org, brand, p.id, true)} submitLabel="Accept" className="flex" />
                        <ActionForm action={decideProposal.bind(null, org, brand, p.id, false)} submitLabel="Reject" variant="secondary" className="flex" />
                      </div>
                      ) : null}
                    </div>
                  ))}
                  {canWrite ? (
                    <ActionForm action={confirmSection.bind(null, org, brand, section)} submitLabel="Confirm section" resumeKey={section}>
                      {current ? <input type="hidden" name="current" value={body(current.content)} /> : null}
                      <input type="hidden" name="expected_version" value={current?.version ?? 0} />
                      <Textarea
                        aria-label={`${human(section)} guideline`}
                        name="text"
                        defaultValue={current ? body(current.content) : ""}
                        className="min-h-32"
                        maxLength={20000}
                      />
                    </ActionForm>
                  ) : current ? (
                    <p className="whitespace-pre-wrap text-sm">{body(current.content)}</p>
                  ) : (
                    <p className="text-[0.8125rem] text-fg-muted">Not written yet.</p>
                  )}
                </div>
              </details>
            </Card>
          );
        })}
      </div>
    </>
  );
}
