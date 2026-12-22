import { Card, PageHeader } from "@mos/ui";

import { FlowKey, FlowLater, FlowMap, FlowRoad } from "@/components/flow-map";
import { api, data } from "@/lib/api";
import { FLOW_CHANNELS, flowRows } from "@/lib/how-it-works";
import { can, rightsIn } from "@/lib/roles";

/** The bird's-eye flow from setup to results, for each channel, with this business's own state. */
export default async function HowItWorks({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ channel?: string }>;
}) {
  const { org, brand } = await params;
  const { channel } = await searchParams;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/how-it-works`);
  const [accounts, me] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", { params: { path: { org_id: org, brand_id: brand } } })
      .then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  const canConnect = can(rightsIn(me, org), "integrations.manage");
  const rows = flowRows(accounts);
  // Open the asked-for channel, else the first one connected, else Instagram.
  const open =
    FLOW_CHANNELS.find((c) => c.key === channel)?.key ??
    rows.find((r) => r.connection === "real" || r.connection === "practice")?.channel.key ??
    FLOW_CHANNELS[0]!.key;

  return (
    <>
      <PageHeader title="How it works" description="From setup to results, for every channel." />
      <div className="flex flex-col gap-8">
        <Card className="flex flex-col gap-6 py-8">
          <FlowRoad />
          <FlowKey />
        </Card>
        <FlowMap rows={rows} base={base} open={open} canConnect={canConnect} />
        <section aria-label="Coming later" className="flex flex-col gap-3">
          <h2 className="font-medium">Coming later</h2>
          <FlowLater />
        </section>
      </div>
    </>
  );
}
