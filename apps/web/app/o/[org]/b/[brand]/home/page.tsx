import { Badge, Card, PageHeader } from "@mos/ui";

import { api, data } from "@/lib/api";

interface Step {
  label: string;
  done: boolean;
  detail: string;
}

export default async function BrandHome({
  params,
}: {
  params: Promise<{ org: string; brand: string }>;
}) {
  const { org, brand } = await params;
  const client = await api(`/o/${org}/b/${brand}/home`);
  const path = { params: { path: { org_id: org, brand_id: brand } } };
  const [profile, guidelines, objectives, weights, documents, facts] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/profile", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/guidelines", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", path).then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objective-weights", path)
      .then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/knowledge/documents", path)
      .then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/facts", path).then((r) => data(r)),
  ]);
  const ready = documents.filter((d) => d.status === "ready").length;
  const incomplete = objectives.filter((o) => o.missing.length > 0).length;
  const steps: Step[] = [
    {
      label: "Company profile",
      done: profile !== null,
      detail: profile ? `Version ${profile.version}` : "Not started",
    },
    {
      label: "Brand guidelines",
      done: guidelines.missing_sections.length === 0,
      detail: `${guidelines.confirmed.length} of ${
        guidelines.confirmed.length + guidelines.missing_sections.length
      } sections confirmed, ${guidelines.pending_proposals.length} proposals waiting`,
    },
    {
      label: "Objectives and KPI targets",
      done: objectives.length > 0 && incomplete === 0,
      detail:
        objectives.length === 0
          ? "No objectives yet"
          : `${objectives.length} objectives, ${incomplete} still missing targets or constraints`,
    },
    {
      label: "Objective weights",
      done: weights.version !== null,
      detail: weights.version ? `Version ${weights.version}` : "Not set",
    },
    {
      label: "Knowledge base",
      done: ready > 0,
      detail: `${ready} searchable documents, ${facts.confirmed.length} confirmed facts`,
    },
  ];
  const remaining = steps.filter((s) => !s.done).length;
  return (
    <>
      <PageHeader
        title="Home"
        description={
          remaining === 0
            ? "Setup is complete for this brand."
            : `${remaining} setup steps remain before agents can plan for this brand.`
        }
      />
      <Card>
        <h2 className="mb-4 font-medium">Brand setup</h2>
        <ol className="flex flex-col divide-y divide-border">
          {steps.map((step) => (
            <li key={step.label} className="flex items-center justify-between gap-4 py-3">
              <div>
                <p className="text-sm font-medium">{step.label}</p>
                <p className="text-[13px] text-fg-muted">{step.detail}</p>
              </div>
              <Badge tone={step.done ? "success" : "neutral"}>{step.done ? "Done" : "To do"}</Badge>
            </li>
          ))}
        </ol>
      </Card>
    </>
  );
}
