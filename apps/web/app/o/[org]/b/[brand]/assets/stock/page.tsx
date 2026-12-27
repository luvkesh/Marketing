import { Badge, Button, Card, EmptyState, Field, InlineAlert, Input, PageHeader, Segmented } from "@mos/ui";
import Link from "next/link";

import { BackLink } from "@/components/back-link";
import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { api, data } from "@/lib/api";
import type { FormState } from "@/lib/form";
import {
  STOCK_KIND_ART,
  STOCK_KIND_LABEL,
  STOCK_KINDS,
  type StockItem,
  clipLength,
  noLibraryAnswered,
  sourceNote,
  sourcesFor,
  stockKind,
  stockPage,
  uniqueItems,
} from "@/lib/stock";

import { keepStock } from "./actions";
import { StockPreview } from "./stock-preview";

type Search = { q?: string; kind?: string; source?: string; page?: string };

const IDEAS = ["beach holiday", "coffee", "city at night", "festival lights", "mountains", "family dinner"];

export default async function FreeLibraries({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Search>;
}) {
  const { org, brand } = await params;
  const search = await searchParams;
  const base = `/o/${org}/b/${brand}/assets`;
  const here = `${base}/stock`;
  const kind = stockKind(search.kind);
  const q = search.q?.trim().slice(0, 100) || "";
  const page = stockPage(search.page);
  const client = await api(here);
  const path = { org_id: org, brand_id: brand };
  const sources = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/stock/sources", { params: { path } }).then((r) => data(r));
  const offered = sourcesFor(sources, kind);
  const source = offered.some((s) => s.name === search.source) ? search.source : undefined;
  const found = q
    ? await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/stock/search", {
        params: { path, query: { kind, q, source, page } },
      })
    : null;
  const results = found?.data ?? null;
  const failed = found && !found.data;
  const link = (change: Partial<Search>) => {
    const next = new URLSearchParams({ kind, q, ...(source ? { source } : {}), ...change } as Record<string, string>);
    for (const [k, v] of [...next.entries()]) if (!v) next.delete(k);
    return `${here}?${next.toString()}`;
  };
  const more = results?.sources.some((s) => s.has_more) ?? false;
  const notes = (results?.sources ?? []).map(sourceNote).filter((n): n is string => n !== null);

  return (
    <>
      <PageHeader
        title="Free photos, videos and sounds"
        description="Search free libraries and save what you like to your Media library. Only files you may use in ads and change are shown, and each one keeps its credit."
        actions={
          <BackLink className="text-[0.8125rem] text-accent hover:underline" href={base}>
            Media library
          </BackLink>
        }
      />
      {sources.length === 0 ? (
        <Card>
          <InlineAlert tone="info" title="No free libraries are turned on for this workspace yet.">
            An admin turns them on with each library&apos;s key. Until then you can upload your own files in the{" "}
            <Link className="text-accent hover:underline" href={base}>
              Media library
            </Link>
            .
          </InlineAlert>
        </Card>
      ) : (
        <>
          <form method="get" action={here} role="search" aria-label="Search free libraries" className="mb-4 flex flex-col gap-4">
            <Segmented
              name="kind"
              legend="What are you looking for?"
              defaultValue={kind}
              options={STOCK_KINDS.map((k) => ({
                value: k,
                label: STOCK_KIND_LABEL[k],
                icon: <Art name={STOCK_KIND_ART[k]} size={24} />,
              }))}
            />
            <div className="flex flex-wrap items-end gap-3">
              {/* Wide enough for the example words in full. */}
              <div className="min-w-0 flex-1 sm:max-w-md sm:min-w-[20rem]">
                <Field id="q" label="Search">
                  <Input id="q" name="q" defaultValue={q} placeholder="For example: beach at sunset" maxLength={100} required />
                </Field>
              </div>
              <Button type="submit">Search</Button>
            </div>
          </form>

          {q ? (
            <nav aria-label="Libraries" className="mos-chips mb-4">
              <Link
                className="mos-chip"
                aria-current={!source ? "page" : undefined}
                data-on={!source ? "" : undefined}
                href={link({ source: "", page: "" })}>
                All libraries
              </Link>
              {offered.map((s) => (
                <Link
                  key={s.name}
                  className="mos-chip"
                  aria-current={source === s.name ? "page" : undefined}
                  data-on={source === s.name ? "" : undefined}
                  href={link({ source: s.name, page: "" })}
                >
                  {s.label}
                </Link>
              ))}
            </nav>
          ) : null}

          {!q ? (
            <Card>
              <EmptyState title={`Search free ${STOCK_KIND_LABEL[kind].toLowerCase()}`}>
                <span className="flex flex-col items-center gap-3">
                  <span>Try one of these, or write your own.</span>
                  <span className="mos-chips justify-center">
                    {IDEAS.map((idea) => (
                      <Link key={idea} className="mos-chip" href={link({ q: idea, page: "" })}>
                        {idea}
                      </Link>
                    ))}
                  </span>
                </span>
              </EmptyState>
            </Card>
          ) : failed ? (
            <InlineAlert tone="danger" title="The search did not work. Try other words, or try again soon." />
          ) : results && results.items.length === 0 && noLibraryAnswered(results.sources) ? (
            <InlineAlert
              tone="warning"
              title={
                results.sources.length === 1
                  ? "The library could not be reached, so nothing was searched. Try again soon."
                  : "None of the libraries could be reached, so nothing was searched. Try again soon."
              }
            />
          ) : results && results.items.length === 0 ? (
            <Card>
              <EmptyState title="Nothing found">Try other words, or another kind of file.</EmptyState>
            </Card>
          ) : results ? (
            <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4" data-testid="stock-results">
              {uniqueItems(results.items).map((item) => (
                <li key={`${item.source}:${item.id}`}>
                  <StockTile item={item} keep={keepStock.bind(null, org, brand)} />
                </li>
              ))}
            </ul>
          ) : null}

          {notes.length ? (
            <ul className="mt-4 flex flex-col gap-2">
              {notes.map((n) => (
                <li key={n}>
                  <InlineAlert compact tone="warning" title={n} />
                </li>
              ))}
            </ul>
          ) : null}

          {results && (page > 1 || more) ? (
            <div className="mt-6 flex gap-3">
              {page > 1 ? (
                <Button asChild variant="secondary">
                  <Link href={link({ page: String(page - 1) })}>Back</Link>
                </Button>
              ) : null}
              {more && page < 20 ? (
                <Button asChild variant="secondary">
                  <Link href={link({ page: String(page + 1) })}>More results</Link>
                </Button>
              ) : null}
            </div>
          ) : null}

          <p className="mt-8 text-[0.75rem] text-fg-muted">
            Free files from{" "}
            {sources.map((s, i) => (
              <span key={s.name}>
                {i ? (i === sources.length - 1 ? " and " : ", ") : ""}
                <a className="text-accent hover:underline" href={s.home_url} target="_blank" rel="noreferrer">
                  {s.label}
                </a>
              </span>
            ))}
            . Each file keeps the licence its library gives it.
          </p>
        </>
      )}
    </>
  );
}

function StockTile({
  item,
  keep,
}: {
  item: StockItem;
  keep: (state: FormState, form: FormData) => Promise<FormState>;
}) {
  const length = clipLength(item.duration_ms);
  return (
    <Card className="flex h-full flex-col gap-2 overflow-hidden p-0" data-testid="stock-item">
      <div className="relative aspect-[4/3] bg-surface-muted">
        {item.kind === "sound" ? (
          <div className="grid h-full place-items-center gap-2 px-4">
            <Art name="bell" size={56} />
            {item.preview_url ? (
              <audio src={item.preview_url} controls preload="none" aria-label={`Listen to ${item.title}`} className="w-full" />
            ) : null}
          </div>
        ) : item.preview_url ? (
          <StockPreview src={item.preview_url} alt={item.title} />
        ) : (
          <p className="grid h-full place-items-center text-[0.8125rem] text-fg-muted">No preview</p>
        )}
        {item.kind === "video" && length ? (
          <span className="absolute bottom-2 right-2">
            <Badge tone="neutral">Video · {length}</Badge>
          </span>
        ) : null}
      </div>
      <div className="flex flex-1 flex-col gap-2 px-4 pb-4">
        <a href={item.page_url} target="_blank" rel="noreferrer" className="line-clamp-2 font-medium hover:underline">
          {item.title}
        </a>
        <p className="text-[0.75rem] text-fg-muted">
          {item.creator ? (
            <>
              by{" "}
              {item.creator_url ? (
                <a className="hover:underline" href={item.creator_url} target="_blank" rel="noreferrer">
                  {item.creator}
                </a>
              ) : (
                item.creator
              )}
              {item.kind === "sound" && length ? ` · ${length}` : ""}
            </>
          ) : item.kind === "sound" && length ? (
            length
          ) : null}
        </p>
        <div className="flex flex-wrap gap-1.5">
          <Badge tone={item.credit_required ? "warning" : "success"}>
            {item.credit_required ? "Credit needed" : "No credit needed"}
          </Badge>
        </div>
        <p className="text-[0.75rem] text-fg-muted">
          <a className="hover:underline" href={item.licence_url} target="_blank" rel="noreferrer">
            {item.licence_name}
          </a>
          {item.credit_required ? ` · Credit: ${item.credit}` : ""}
        </p>
        <div className="mt-auto">
          <ActionForm action={keep} submitLabel="Save to my files" pendingLabel="Saving…" variant="secondary" className="flex flex-col gap-2">
            <input type="hidden" name="source" value={item.source} />
            <input type="hidden" name="kind" value={item.kind} />
            <input type="hidden" name="id" value={item.id} />
          </ActionForm>
        </div>
      </div>
    </Card>
  );
}
