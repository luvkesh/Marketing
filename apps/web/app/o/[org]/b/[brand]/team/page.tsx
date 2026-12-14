import { Badge, Card, PageHeader } from "@mos/ui";

import { api, data } from "@/lib/api";

export default async function Team({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const client = await api(`/o/${org}/b/${brand}/team`);
  const [members, brands] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/members", { params: { path: { org_id: org } } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands", { params: { path: { org_id: org } } }).then((r) => data(r)),
  ]);
  const brandName = new Map(brands.map((b) => [b.id, b.name]));
  return (
    <>
      <PageHeader title="Team" description="Who can access this organization, and with which role." />
      <Card className="overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead className="border-b border-border text-left text-[13px] text-fg-muted">
            <tr>
              <th className="px-4 py-2 font-medium">Person</th>
              <th className="px-4 py-2 font-medium">Role</th>
              <th className="px-4 py-2 font-medium">Brands</th>
              <th className="px-4 py-2 font-medium">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {members.map((m) => (
              <tr key={m.id}>
                <td className="px-4 py-2">
                  <p className="font-medium">{m.name ?? m.email}</p>
                  {m.name ? <p className="text-[13px] text-fg-muted">{m.email}</p> : null}
                </td>
                <td className="px-4 py-2">{m.role}</td>
                <td className="px-4 py-2 text-fg-muted">
                  {m.brand_ids === null
                    ? "All brands"
                    : m.brand_ids.map((id) => brandName.get(id) ?? "Unknown").join(", ")}
                </td>
                <td className="px-4 py-2">
                  <Badge tone={m.status === "active" ? "success" : "neutral"}>{m.status}</Badge>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </>
  );
}
