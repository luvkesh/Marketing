import { Card, EmptyState, InlineAlert, PageHeader } from "@mos/ui";
import { redirect } from "next/navigation";

import { Art } from "@/components/art";
import { ADMIN_SIGN_IN, adminApi } from "@/lib/admin";
import { type ArtName, pageArtStyle } from "@/lib/art";
import { fileSize } from "@/lib/exports";
import { FORMATS, fileHref, fileLabel, groupTitle, languageRows, madeCount, placeText } from "@/lib/guide-videos";

import { AdminRefused } from "../refused";

export const dynamic = "force-dynamic";

const WHY: Record<string, string> = {
  not_set_up: "The videos' storage is not set up here yet, so there is nothing to download.",
  unreachable: "The videos' storage did not answer. Try again in a minute.",
};

export default async function AdminVideosPage() {
  const client = await adminApi();
  const { data, error, response } = await client.GET("/admin/v1/guide-videos");
  if (response.status === 401) redirect(ADMIN_SIGN_IN);
  if (data === undefined) return <AdminRefused error={error} />;
  const { videos, unavailable } = data;
  return (
    <main className="mx-auto max-w-6xl px-4 py-8" data-page-art="" style={pageArtStyle("clapperboard")}>
      <PageHeader
        title="Videos"
        description="Every Academy lesson and explainer video, with its files to download: the 4K master, and the phone and square versions for social media."
      />
      {unavailable ? (
        <div className="mb-6">
          <InlineAlert tone="warning" title="No files to download right now">
            {WHY[unavailable] ?? WHY.unreachable}
          </InlineAlert>
        </div>
      ) : (
        <section aria-label="At a glance" className="mb-6 flex flex-wrap gap-3">
          {(
            [
              { label: "Videos made", value: `${madeCount(videos, "app")} of ${videos.length}`, art: "clapperboard" },
              { label: "With a 4K master", value: madeCount(videos, "uhd"), art: "star" },
              { label: "With a phone version", value: madeCount(videos, "vertical"), art: "smartphone" },
              { label: "With a square version", value: madeCount(videos, "square"), art: "images" },
            ] satisfies { label: string; value: number | string; art: ArtName }[]
          ).map((s) => (
            <div key={s.label} className="mos-glass-stat flex items-center gap-3">
              <Art name={s.art} size={44} eager />
              <div>
                <p className="text-[0.8125rem] text-fg-muted">{s.label}</p>
                <p className="text-2xl font-semibold tabular-nums">{s.value}</p>
              </div>
            </div>
          ))}
        </section>
      )}
      <Card className="overflow-x-auto p-0" role="region" aria-label="Videos" tabIndex={0}>
        {videos.length === 0 ? (
          <div className="p-4">
            <EmptyState title="No videos yet." />
          </div>
        ) : (
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left">
              <tr>
                <th className="px-4 py-2">Video</th>
                <th className="px-4 py-2">Language</th>
                {FORMATS.map((f) => (
                  <th key={f.key} className="whitespace-nowrap px-4 py-2">
                    {f.label} <span className="font-normal text-fg-muted">{f.hint}</span>
                  </th>
                ))}
              </tr>
            </thead>
            {videos.map((v, at) => {
              const group = groupTitle(v);
              const rows = languageRows(v);
              const name = (
                <th
                  scope="rowgroup"
                  rowSpan={Math.max(1, rows.length)}
                  className="min-w-56 px-4 py-3 text-left font-normal"
                >
                  <span className="block text-[0.8125rem] text-fg-muted">{placeText(v)}</span>
                  <span className="font-medium">{v.title}</span>
                </th>
              );
              return (
                <tbody key={v.id} className="border-b border-border align-top last:border-0">
                  {at === 0 || groupTitle(videos[at - 1]!) !== group ? (
                    <tr className="border-b border-border">
                      <th colSpan={FORMATS.length + 2} scope="colgroup" className="px-4 pb-2 pt-5 text-left text-base">
                        {group}
                      </th>
                    </tr>
                  ) : null}
                  {rows.length === 0 ? (
                    <tr>
                      {name}
                      <td colSpan={FORMATS.length + 1} className="px-4 py-3 text-fg-muted">
                        Not made yet
                      </td>
                    </tr>
                  ) : (
                    rows.map((row, i) => (
                      <tr key={row.language}>
                        {i === 0 ? name : null}
                        <td className="px-4 py-3">{row.name}</td>
                        {FORMATS.map((f) => {
                          const file = row.files[f.key];
                          return (
                            <td key={f.key} className="whitespace-nowrap px-4 py-3 tabular-nums">
                              {file ? (
                                // A plain link: the router would fetch the file ahead of the press.
                                <a
                                  className="underline"
                                  href={fileHref(v.id, row.language, f.key)}
                                  aria-label={fileLabel(v, file)}
                                >
                                  {fileSize(file.bytes)}
                                </a>
                              ) : (
                                <span className="text-fg-muted">Not made</span>
                              )}
                            </td>
                          );
                        })}
                      </tr>
                    ))
                  )}
                </tbody>
              );
            })}
          </table>
        )}
      </Card>
    </main>
  );
}
