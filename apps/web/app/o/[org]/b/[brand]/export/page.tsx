import { Badge, Card, Disclosure, EmptyState, Field, InlineAlert, Input, PageHeader, Textarea } from "@mos/ui";

import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { DownloadButton } from "@/components/download-button";
import { api, data } from "@/lib/api";
import { dataMessage, deletionNotice, fileSize, inProgress, rowCount, stalled, STATUS } from "@/lib/exports";

import { cancelDeletion, downloadErasureCopy, downloadExport, requestExport, scheduleDeletion } from "./actions";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";
import { count } from "@/lib/numbers";
import { can, canOrgWide, rightsIn } from "@/lib/roles";


export default async function DataExportPage({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ done?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const doneParam = (await searchParams).done;
  const done = dataMessage(doneParam);
  const base = `/o/${org}/b/${brand}/export`;
  const pausesHref = `/o/${org}/b/${brand}/pauses`;
  const kept = (Array.isArray(doneParam) ? doneParam[0] : doneParam) === "deletion_cancelled";
  const client = await api(base);
  const me = data(await client.GET("/api/v1/me"), base);
  const rights = rightsIn(me, org);
  const header = (
    <PageHeader
      title="Export & delete"
      description="Download everything this business holds in AutoGrow X, or delete the business and its data."
    />
  );
  if (!can(rights, "org.export")) {
    return (
      <>
        {header}
        <EmptyState title="Only your Super Admin can export or delete the business's data." />
      </>
    );
  }
  if (!canOrgWide(me, org, "org.export")) {
    return (
      <>
        {header}
        <EmptyState title="Only someone who can see every brand can export or delete the organization's data." />
      </>
    );
  }
  const orgPath = { params: { path: { org_id: org } } };
  const [exports, organization, deletion, erasures] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/exports", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/deletion", orgPath).then((r) => data(r, base)),
    // Customers erased at their request on this brand (soft: the page shows without it).
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/customer-erasures", {
        params: { path: { org_id: org, brand_id: brand } },
      })
      .then((r) => r.data ?? []),
  ]);
  // A stuck export (queued or being made far longer than usual) stops the polling and lets
  // the owner start again, which stops it.
  const busy = inProgress(exports);
  const stuck = stalled(exports);

  return (
    <>
      {header}
      {busy ? <PollRefresh seconds={5} /> : null}
      <div className="flex max-w-4xl flex-col gap-4">
        {done ? (
          <InlineAlert tone="success" title={done}>
            {kept ? (
              <Link className="text-accent hover:underline" href={pausesHref}>
                Release the pause on the Pause page
              </Link>
            ) : null}
          </InlineAlert>
        ) : null}
        <Card role="region" aria-label="New export" className="flex flex-col gap-3">
          <h2 className="font-medium">New export</h2>
          <p className="text-sm">
            One ZIP file with everything for every brand: goals, approvals, numbers, the activity history and so on, plus the
            team&apos;s names and email addresses. You confirm it&apos;s you first, and the file can be downloaded for 7
            days.
          </p>
          <Disclosure label="What is in the file, and what is not" openLabel="Hide what is in the file">
            <p className="mt-2 text-[0.8125rem] text-fg-muted">
              Inside: a <code>manifest.json</code> listing the contents, and one JSON Lines file per kind of record. Not
              included: saved platform sign-ins and other secrets, which only work inside the app; search indexes, which
              are rebuilt from your documents; and the uploaded files themselves (their records and storage names are
              included). Each download is recorded in the activity history.
            </p>
          </Disclosure>
          {busy ? (
            <p className="text-sm">An export is being made. You can ask for another once it is finished.</p>
          ) : stuck ? (
            <>
              <InlineAlert tone="warning" title="This export is taking longer than usual">
                It may have stopped. You can start again: the stuck export is stopped and a new one is made.
              </InlineAlert>
              <ActionForm action={requestExport.bind(null, org, brand)} submitLabel="Start again" pendingLabel="Asking…" />
            </>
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
              <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted">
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
                      <p className="text-[0.8125rem] text-fg-muted">by {e.requested_by_name?.trim() || e.requested_by_email}</p>
                    </td>
                    <td className="px-4 py-2">
                      <Badge tone={STATUS[e.status].tone}>{STATUS[e.status].label}</Badge>
                      {e.status === "failed" && e.error ? <p className="mt-1 text-[0.8125rem] text-danger">{e.error}</p> : null}
                      {e.stalled ? <p className="mt-1 text-[0.8125rem] text-fg-muted">Taking longer than usual</p> : null}
                    </td>
                    <td className="px-4 py-2 text-fg-muted">
                      {e.size_bytes !== null ? (
                        <>
                          <p>
                            {fileSize(e.size_bytes)} · {count(rowCount(e.tables))} records
                          </p>
                          {e.sha256 ? (
                            <Disclosure label="Check the download" openLabel="Hide the check">
                              <p className="text-[0.75rem]">
                                The file&apos;s fingerprint (SHA-256). A checksum tool shows the same on an unchanged
                                download:
                              </p>
                              <p className="break-all font-mono text-[0.75rem]">{e.sha256}</p>
                            </Disclosure>
                          ) : null}
                        </>
                      ) : null}
                    </td>
                    <td className="px-4 py-2">
                      {e.status === "ready" ? (
                        <>
                          <DownloadButton getLink={downloadExport.bind(null, org, brand, e.id)} />
                          {e.expires_at ? (
                            <p className="mt-1 text-[0.8125rem] text-fg-muted">Until {when(e.expires_at)}</p>
                          ) : null}
                        </>
                      ) : e.status === "expired" ? (
                        <span className="text-[0.8125rem] text-fg-muted">The file has been deleted.</span>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <Card role="region" aria-label="Erased customers" className="flex flex-col gap-3" data-testid="erased-customers">
          <h2 className="font-medium">Erased customers</h2>
          <p className="text-sm">
            Customers whose comments and messages were erased at their request, on this brand. A copy of what was erased
            is kept for a year as proof, then deleted; only your Super Admin can download it. The short record of each
            erase (who, when, how many items) is kept for good.
          </p>
          {erasures.length === 0 ? (
            <EmptyState title="No customer has been erased." />
          ) : (
            <ul className="divide-y divide-border text-sm">
              {erasures.map((e) => (
                <li key={e.id} className="flex flex-wrap items-center justify-between gap-3 py-2">
                  <div>
                    <p>{when(e.at)}</p>
                    <p className="text-[0.8125rem] text-fg-muted">
                      {count(e.messages)} messages{e.leads ? `, ${count(e.leads)} leads` : ""}
                      {e.keep_until ? ` · copy kept until ${when(e.keep_until)}` : ""}
                    </p>
                  </div>
                  {e.has_copy ? (
                    <DownloadButton label="Download the copy" getLink={downloadErasureCopy.bind(null, org, brand, e.id)} />
                  ) : (
                    <span className="text-[0.8125rem] text-fg-muted">The copy has been deleted.</span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card role="region" aria-label="Delete this business" className="flex flex-col gap-3 border-danger/40">
          <h2 className="font-medium">Delete this business</h2>
          {deletion ? (
            <>
              <InlineAlert tone="warning" title={deletionNotice(deletion)}>
                Asked by {deletion.requested_by_name?.trim() || deletion.requested_by_email || "a former member"} on {when(deletion.created_at)}; the data
                goes on {when(deletion.purge_after)}.
                {deletion.reason ? <> Reason: {deletion.reason}</> : null}
              </InlineAlert>
              {deletion.status === "scheduled" ? (
                <ActionForm
                  action={cancelDeletion.bind(null, org, brand)}
                  submitLabel="Keep this business"
                  pendingLabel="Cancelling…"
                  variant="secondary"
                >
                  <p className="text-sm">
                    Cancelling keeps all data. Everything stays paused until someone releases the pause on the{" "}
                    <Link className="text-accent hover:underline" href={pausesHref}>
                      Pause page
                    </Link>
                    .
                  </p>
                </ActionForm>
              ) : null}
            </>
          ) : (
            <>
              <p className="text-sm">
                Every brand, its content, connections, numbers and history are deleted 30 days after you ask, and the
                members lose access. Until then the whole business is paused, and you can cancel the deletion here. Export
                first if you need a copy. The activity history is kept, as the law and our retention policy require.
              </p>
              <ActionForm
                action={scheduleDeletion.bind(null, org, brand)}
                submitLabel="Delete business"
                pendingLabel="Scheduling…"
                variant="danger"
              >
                <Field id="confirm_name" label={`Type the business's name (${organization.name}) to confirm`}>
                  <Input id="confirm_name" name="confirm_name" autoComplete="off" required maxLength={200} />
                </Field>
                <Field id="deletion_reason" label="Reason (optional)">
                  <Textarea id="deletion_reason" name="reason" maxLength={500} rows={2} />
                </Field>
              </ActionForm>
            </>
          )}
        </Card>
      </div>
    </>
  );
}
