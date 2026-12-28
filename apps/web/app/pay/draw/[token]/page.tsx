import { Badge, Card, InlineAlert } from "@mos/ui";
import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { Art } from "@/components/art";
import { CopyField } from "@/components/copy-field";
import { readDraw } from "@/lib/draw-page";
import { checkDraw, checkProgram } from "@/lib/giveaways";

export const dynamic = "force-dynamic";

const INDIA_TIME = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" });
const when = (iso: string) => `${INDIA_TIME.format(new Date(iso))} India time`;

export async function generateMetadata({ params }: { params: Promise<{ token: string }> }): Promise<Metadata> {
  const record = await readDraw((await params).token);
  return {
    title: record ? `${record.title} · ${record.brand}` : "Giveaway",
    robots: { index: false, follow: false },
    referrer: "no-referrer",
  };
}

/**
 * A giveaway's public record (Lucky Draw): the rules from the start, and after the draw the
 * frozen entry list, the secret and every pick, checked again on this page by code that is
 * not the code that drew. Readers have no account here.
 */
export default async function DrawRecordPage({ params }: { params: Promise<{ token: string }> }) {
  const record = await readDraw((await params).token);
  if (!record) notFound();
  const check = checkDraw(record);
  const winners = record.picks.filter((p) => p.status !== "set_aside");
  return (
    <main className="mx-auto flex max-w-2xl flex-col gap-4 px-4 py-12">
      <Card className="flex flex-col gap-3">
        <div className="flex items-center gap-3">
          <Art name={record.status === "drawn" ? "party-popper" : "gift"} size={48} />
          <div className="min-w-0">
            <p className="text-[0.8125rem] text-fg-muted">{record.brand}</p>
            <h1 className="text-lg font-semibold wrap-anywhere">{record.title}</h1>
          </div>
        </div>
        <p className="text-sm wrap-anywhere">Prize: {record.prize}</p>
        <p className="text-sm text-fg-muted">
          Entries {when(record.opens_at)} to {when(record.closes_at)}.
        </p>
        {record.post_url ? (
          <a className="text-sm text-accent hover:underline" href={record.post_url} rel="nofollow noopener">
            See the post
          </a>
        ) : null}
      </Card>

      {record.status === "cancelled" ? (
        <InlineAlert tone="warning" title="This giveaway was called off">
          {record.cancel_reason ?? "No reason was given."}
        </InlineAlert>
      ) : null}

      {record.status === "drawn" ? (
        <Card role="region" aria-labelledby="winners" className="flex flex-col gap-3">
          <h2 id="winners" className="font-medium">
            {winners.length === 1 ? "Winner" : "Winners"}
          </h2>
          {record.picks.length === 0 ? (
            <p className="text-sm">No comment followed the rules, so there is no winner.</p>
          ) : (
            <ol className="flex flex-col divide-y divide-border" data-testid="draw-picks">
              {record.picks.map((p) => (
                <li key={p.round} className="flex flex-wrap items-center gap-2 py-2 text-sm">
                  <span className="text-fg-muted">Draw {p.round}</span>
                  <span className="font-medium wrap-anywhere">{p.name}</span>
                  <span className="text-fg-muted">entry {p.position}</span>
                  {p.status === "confirmed" ? <Badge tone="success">winner</Badge> : null}
                  {p.status === "picked" ? <Badge tone="warning">being contacted</Badge> : null}
                  {p.status === "set_aside" ? <Badge tone="neutral">set aside{p.set_aside_reason ? `: ${p.set_aside_reason}` : ""}</Badge> : null}
                </li>
              ))}
            </ol>
          )}
          {record.drawn_at ? <p className="text-[0.8125rem] text-fg-muted">Drawn {when(record.drawn_at)}.</p> : null}
        </Card>
      ) : null}

      <Card role="region" aria-labelledby="fair" className="flex flex-col gap-3" data-testid="draw-check">
        <div className="flex items-center gap-3">
          <Art name="shield-check" size={40} />
          <h2 id="fair" className="font-medium">
            How you know it was fair
          </h2>
        </div>
        <p className="text-sm">
          When the giveaway opened, the fingerprint of a secret number was published here. The draw uses only that secret and the list of entries, so
          nobody could choose the winner, not even the business.
        </p>
        <CopyField label="Fingerprint published at the start" value={record.seed_hash} />
        {check.status === "not_drawn" ? (
          <p className="text-sm text-fg-muted">The secret is shown here once the winners are drawn.</p>
        ) : (
          <>
            {check.status === "ok" ? (
              <InlineAlert tone="success" title="Checked again on this page">
                {check.checks.join(" ")}
              </InlineAlert>
            ) : (
              <InlineAlert tone="danger" title="This draw does not check out">
                {check.problem}
              </InlineAlert>
            )}
            <CopyField label="The secret" value={record.seed ?? ""} />
            <CopyField label="The entry list's fingerprint" value={record.entries_hash ?? ""} />
            <CopyField label="Check it yourself (Python 3)" value={checkProgram(record)} multiline />
          </>
        )}
      </Card>

      {record.status === "drawn" && record.entries.length > 0 ? (
        <Card role="region" aria-labelledby="entries" className="flex flex-col gap-3">
          <h2 id="entries" className="font-medium">
            Every entry ({record.entries.length})
          </h2>
          <p className="text-[0.8125rem] text-fg-muted">
            One per person, in the order they commented. Names are shortened. Each code is the SHA-256 of the platform&apos;s id for that comment.
          </p>
          <ol className="flex max-h-96 flex-col overflow-y-auto text-sm" data-testid="draw-entries">
            {record.entries.map((e) => (
              <li key={e.position} className="flex gap-2 py-1">
                <span className="w-10 shrink-0 tabular-nums text-fg-muted">{e.position}</span>
                <span className="w-28 shrink-0 wrap-anywhere">{e.name}</span>
                <span className="min-w-0 truncate font-mono text-[0.75rem] text-fg-muted">{e.entry_hash}</span>
              </li>
            ))}
          </ol>
        </Card>
      ) : null}

      <Card role="region" aria-labelledby="the-rules" className="flex flex-col gap-3">
        <h2 id="the-rules" className="font-medium">
          The rules
        </h2>
        <p className="text-sm whitespace-pre-line wrap-anywhere">{record.rules_text}</p>
      </Card>
    </main>
  );
}
