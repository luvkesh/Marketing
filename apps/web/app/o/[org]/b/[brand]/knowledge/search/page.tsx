import { Badge, Button, Card, EmptyState, Input, PageHeader, Select } from "@mos/ui";

import { KnowledgeTabs } from "@/components/knowledge-tabs";
import { api, data } from "@/lib/api";

const MODES = ["hybrid", "keyword", "semantic"] as const;
const MODE_LABEL: Record<(typeof MODES)[number], string> = {
  hybrid: "Words and meaning",
  keyword: "Exact words",
  semantic: "Meaning only",
};
type Mode = (typeof MODES)[number];

export default async function KnowledgeSearch({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ q?: string; mode?: string }>;
}) {
  const { org, brand } = await params;
  const { q = "", mode: rawMode } = await searchParams;
  const mode: Mode = (MODES as readonly string[]).includes(rawMode ?? "") ? (rawMode as Mode) : "hybrid";
  const base = `/o/${org}/b/${brand}/knowledge`;
  const client = await api(`${base}/search`);
  const query = q.trim();
  const result =
    query.length >= 2
      ? data(
          await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/knowledge/search", {
            params: { path: { org_id: org, brand_id: brand }, query: { q: query, mode, limit: 20 } },
          }),
        )
      : null;
  const wordsOnly = result?.embedding_model.startsWith("local:") ?? false;
  return (
    <>
      <PageHeader title="Knowledge" description="Search your documents by words or by meaning." />
      <KnowledgeTabs base={base} active="/search" />
      <form className="mb-6 flex flex-wrap gap-2" role="search">
        <Input name="q" defaultValue={query} placeholder="e.g. cancellation policy" aria-label="Search" className="max-w-md" />
        <Select name="mode" defaultValue={mode} aria-label="Search by" className="w-44">
          {MODES.map((m) => (
            <option key={m} value={m}>
              {MODE_LABEL[m]}
            </option>
          ))}
        </Select>
        <Button type="submit">Search</Button>
      </form>
      {query.length === 1 ? <p className="text-[13px] text-fg-muted">Type at least 2 letters to search.</p> : null}
      {result ? (
        <>
          <p className="mb-3 text-[13px] text-fg-muted">
            {result.results.length} result{result.results.length === 1 ? "" : "s"}
            {wordsOnly ? " · searched by words only (local setup)" : ""}
          </p>
          {result.results.length === 0 ? (
            <EmptyState title="Nothing found">Try other words, or upload more documents.</EmptyState>
          ) : (
            <ol className="flex flex-col gap-3">
              {result.results.map((r) => (
                <li key={r.chunk_id}>
                  <Card>
                    <div className="mb-2 flex flex-wrap items-center gap-2">
                      <span className="font-medium">{r.document_title}</span>
                      {r.page_start ? (
                        <span className="text-[12px] text-fg-muted">
                          p. {r.page_start}
                          {r.page_end && r.page_end !== r.page_start ? `–${r.page_end}` : ""}
                        </span>
                      ) : null}
                      {/* A words-only setup has no real meaning match: its "meaning" score is a stand-in. */}
                      {r.matched.filter((m) => !(wordsOnly && m === "semantic")).map((m) => (
                        <Badge key={m} tone="info">
                          {m === "keyword" ? "Same words" : m === "semantic" ? "Same meaning" : m}
                        </Badge>
                      ))}
                      {r.trust !== "internal" ? <Badge tone="warning">From outside, not checked</Badge> : null}
                    </div>
                    <p className="line-clamp-4 text-sm text-fg-muted">{r.text}</p>
                  </Card>
                </li>
              ))}
            </ol>
          )}
        </>
      ) : null}
    </>
  );
}
