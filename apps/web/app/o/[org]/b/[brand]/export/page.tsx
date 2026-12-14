import { Badge, Card, EmptyState, InlineAlert, PageHeader } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { EXPORT_ROLES, exportMessage, fileSize, inProgress, rowCount, STATUS } from "@/lib/exports";

import { downloadExport, requestExport } from "./actions";

const when = (iso: string) =>
  new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" });

export default async function DataExportPage({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ done?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const done = exportMessage((await searchParams).done);
  const base = `/o/${org}/b/${brand}/export`;
  const client = await api(base);
  const me = data(await client.GET("/api/v1/me"), base);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const header = (
    <PageHeader
      title="Data export"
      description="Download everything this organization holds in Marketing OS, for your records or to move it elsewhere."
    />
  );
  if (!EXPORT_ROLES.includes(role)) {
    return (
      <>
        {header}
        <EmptyState title="Only owners can export the organization's data." />
      </>
    );
  }
  const exports = data(
    await client.GET("/api/v1/orgs/{org_id}/exports", { params: { path: { org_id: org } } }),
    base,
  );
  const busy = inProgress(exports);

  return (
    <>
      {header}
      {busy ? <PollRefresh seconds={5} /> : null}
      <div className="flex max-w-4xl flex-col gap-4">
        {done ? <InlineAlert tone="success" title={done} /> : null}
        <Card role="region" aria-label="New export" className="flex flex-col gap-3">
          <h2 className="font-medium">New export</h2>
          <p className="text-sm">
            One ZIP file covering every brand: a <code>manifest.json</code> listing what is inside, and one JSON Lines file
            per kind of record (brands, objectives, approvals, metrics, the audit log and so on), plus the members&apos;
            names and email addresses.
          </p>
          <p className="text-[13px] text-fg-muted">
            Not included: stored platform sign-ins and other secrets, which only work inside Marketing OS; search
            indexes, which are rebuilt from your documents; and uploaded files themselves (their records and storage
            names are included). Asking for an export needs a recent sign-in with a second factor. The file can be
            downloaded for 7 days, and each download is recorded in the audit log.
          </p>
          {busy ? (
            <p className="text-sm">An export is being made. You can ask for another once it is finished.</p>
          ) : (
            <ActionForm action={requestExport.bind(null, org, brand)} submitLabel="Export all data" pendingLabel="Asking…" />
          )}
        </Card>
        <Card className="overflow-x-auto p-0" role="region" aria-label="Exports">
          {exports.length === 0 ? (
            <div className="p-4">
              <EmptyState title="No exports yet." />
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead className="border-b border-border text-left text-[13px] text-fg-muted">
                <tr>
                  <th className="px-4 py-2 font-medium">Asked</th>
                  <th className="px-4 py-2 font-medium">Status</th>
                  <th className="px-4 py-2 font-medium">Contents</th>
                  <th className="px-4 py-2 font-medium">Download</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {exports.map((e) => (
                  <tr key={e.id} aria-label={`Export of ${when(e.created_at)}`}>
                    <td className="px-4 py-2">
                      <p>{when(e.created_at)}</p>
                      <p className="text-[13px] text-fg-muted">by {e.requested_by_email}</p>
                    </td>
                    <td className="px-4 py-2">
                      <Badge tone={STATUS[e.status].tone}>{STATUS[e.status].label}</Badge>
                      {e.status === "failed" && e.error ? <p className="mt-1 text-[13px] text-danger">{e.error}</p> : null}
                    </td>
                    <td className="px-4 py-2 text-fg-muted">
                      {e.size_bytes !== null ? (
                        <>
                          <p>
                            {fileSize(e.size_bytes)} · {rowCount(e.tables).toLocaleString("en-IN")} records
                          </p>
                          {e.sha256 ? (
                            <p className="break-all text-[12px]" title="SHA-256 of the file, to check the download">
                              SHA-256 {e.sha256}
                            </p>
                          ) : null}
                        </>
                      ) : null}
                    </td>
                    <td className="px-4 py-2">
                      {e.status === "ready" ? (
                        <>
                          <ActionForm
                            action={downloadExport.bind(null, org, brand, e.id)}
                            submitLabel="Download"
                            pendingLabel="Preparing…"
                            variant="secondary"
                          />
                          {e.expires_at ? (
                            <p className="mt-1 text-[13px] text-fg-muted">Until {when(e.expires_at)}</p>
                          ) : null}
                        </>
                      ) : e.status === "expired" ? (
                        <span className="text-[13px] text-fg-muted">The file has been deleted.</span>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>
    </>
  );
}
