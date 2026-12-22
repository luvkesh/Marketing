import { Badge, Card, EmptyState, PageHeader } from "@mos/ui";

import { DocumentUpload } from "@/components/document-upload";
import { KnowledgeTabs } from "@/components/knowledge-tabs";
import { api, data } from "@/lib/api";
import { formatBytes, passages, reasonLabel, SCAN_LABEL, STATUS_LABEL, STATUS_TONE } from "@/lib/knowledge";
import { can, roleIn } from "@/lib/roles";

import { cancelUpload, completeUpload, documentStatus, refreshKnowledge, startUpload } from "./actions";

const MAX_BYTES = 25 * 1024 * 1024;

export default async function KnowledgeDocuments({
  params,
}: {
  params: Promise<{ org: string; brand: string }>;
}) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/knowledge`;
  const client = await api(base);
  const [documents, me] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/knowledge/documents", {
        params: { path: { org_id: org, brand_id: brand } },
      })
      .then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  const canWrite = can(roleIn(me, org), "knowledge.write");
  return (
    <>
      <PageHeader
        title="Knowledge"
        description="Your own documents the AI may quote, such as brochures and FAQs. Every file is virus-checked before it is read."
      />
      <KnowledgeTabs base={base} active="" />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <Card className="overflow-x-auto p-0">
          {documents.length === 0 ? (
            <div className="p-5">
              <EmptyState title="No documents yet">Upload brochures, FAQs, policies or product sheets, and your AI team writes from them.</EmptyState>
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead className="border-b border-border text-left text-[13px] text-fg-muted">
                <tr>
                  <th className="px-4 py-2 font-medium">Document</th>
                  <th className="px-4 py-2 font-medium">Size</th>
                  <th className="px-4 py-2 font-medium">Status</th>
                  <th className="px-4 py-2 font-medium">Virus check</th>
                  <th className="px-4 py-2 font-medium" />
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {documents.map((d) => (
                  <tr key={d.id}>
                    <td className="px-4 py-2">
                      <p className="font-medium">{d.title}</p>
                      <p className="text-[12px] text-fg-muted">
                        {d.filename}
                        {d.chunk_count ? ` · ${passages(d.chunk_count)}` : ""}
                        {d.text_truncated ? " · text truncated" : ""}
                      </p>
                    </td>
                    <td className="px-4 py-2 tabular-nums text-fg-muted">{formatBytes(d.size_bytes)}</td>
                    <td className="px-4 py-2">
                      <Badge tone={STATUS_TONE[d.status] ?? "neutral"}>{STATUS_LABEL[d.status] ?? d.status.replaceAll("_", " ")}</Badge>
                      {d.status_reason ? (
                        <p className="mt-0.5 text-[12px] text-fg-muted">{reasonLabel(d.status_reason)}</p>
                      ) : null}
                    </td>
                    <td className="px-4 py-2">
                      {d.scan_status === "pending" && ["rejected", "failed"].includes(d.status) ? (
                        // Refused before the virus check ran: it never will.
                        <span className="text-[13px] text-fg-muted">Not needed</span>
                      ) : d.scan_status === "not_scanned" ? (
                        <Badge tone="warning">Not checked (local setup)</Badge>
                      ) : (
                        <Badge tone={d.scan_status === "clean" ? "success" : d.scan_status === "infected" ? "danger" : "neutral"}>
                          {SCAN_LABEL[d.scan_status] ?? d.scan_status}
                        </Badge>
                      )}
                    </td>
                    <td className="px-4 py-2 text-right">
                      {["stored", "processing", "ready", "unparseable"].includes(d.status) ? (
                        <a className="text-[13px] text-accent hover:underline" href={`${base}/documents/${d.id}/download`}>
                          Download
                        </a>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        {canWrite ? (
        <Card>
          <h2 className="mb-4 font-medium">Upload a document</h2>
          <DocumentUpload
            maxBytes={MAX_BYTES}
            actions={{
              startUpload: startUpload.bind(null, org, brand),
              completeUpload: completeUpload.bind(null, org, brand),
              documentStatus: documentStatus.bind(null, org, brand),
              cancelUpload: cancelUpload.bind(null, org, brand),
              refresh: refreshKnowledge.bind(null, org, brand),
            }}
          />
        </Card>
        ) : null}
      </div>
    </>
  );
}
